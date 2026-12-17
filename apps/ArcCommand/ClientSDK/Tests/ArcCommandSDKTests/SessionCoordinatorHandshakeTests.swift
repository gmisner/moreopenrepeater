import Foundation
import Testing
@testable import ArcCommandSDK

@Test @MainActor func signalingHandshakeRequiresInitialLeaseMatchingHello() async throws {
    let (hub, coordinator, store, directory, now) = try makeHandshakeLab()
    try await LabSignalingHandshakePump.connectSession(
        hub: hub,
        coordinator: coordinator,
        store: store,
        directoryStore: directory,
        now: now
    )
    #expect(store.snapshot.phase == .active)
    #expect(store.snapshot.welcome?.header.requestID != nil)
    #expect(store.snapshot.sessionLeaseToken != nil)
}

@Test @MainActor func signalingHandshakeRejectsStaleSessionLease() async throws {
    let (hub, coordinator, store, directory, now) = try makeHandshakeLab()
    hub.labHandshakeEmitStaleLeaseBeforeCurrent = true
    hub.labHandshakeOmitSessionLeaseGrant = true
    do {
        try await LabSignalingHandshakePump.connectSession(
            hub: hub,
            coordinator: coordinator,
            store: store,
            directoryStore: directory,
            now: now,
            maxSteps: 128
        )
        Issue.record("expected handshake failure without matching lease")
    } catch ArcSessionError.signalingHandshakeFailed {
        #expect(store.snapshot.sessionLeaseToken == nil)
        #expect(store.snapshot.phase != .active)
    } catch {
        Issue.record("unexpected error: \(error)")
    }
}

@Test @MainActor func signalingHandshakeFailsOnTerminalLeaseDenied() async throws {
    let (hub, coordinator, store, _, now) = try makeHandshakeLab()
    hub.labHandshakeInjectLeaseDeniedAfterHello = true
    do {
        try await LabSignalingHandshakePump.connectSession(
            hub: hub,
            coordinator: coordinator,
            store: store,
            directoryStore: ArcDirectoryStore(),
            now: now,
            maxSteps: 256
        )
        Issue.record("expected denial")
    } catch ArcSessionError.signalingHandshakeFailed(let code) {
        #expect(code == "lease.denied")
    } catch {
        Issue.record("unexpected: \(error)")
    }
}

@Test @MainActor func signalingHandshakeFailsWhenLeaseMissing() async throws {
    let (hub, coordinator, store, _, now) = try makeHandshakeLab()
    hub.labHandshakeOmitSessionLeaseGrant = true
    do {
        try await LabSignalingHandshakePump.connectSession(
            hub: hub,
            coordinator: coordinator,
            store: store,
            directoryStore: ArcDirectoryStore(),
            now: now,
            maxSteps: 64
        )
        Issue.record("expected timeout/missing lease")
    } catch ArcSessionError.signalingHandshakeFailed {
        // ok
    } catch {
        Issue.record("unexpected: \(error)")
    }
}

@Test @MainActor func parallelDrainIgnoredDuringHandshake() async throws {
    let (hub, coordinator, store, directory, now) = try makeHandshakeLab()
    hub.labHandshakeEmitStaleLeaseBeforeCurrent = true
    async let connectFinished: Void = coordinator.connect()
    for _ in 0..<512 {
        try? await coordinator.drainAvailableInbound()
        while (try? await hub.runOnceIfPending(now: now)) == true {}
        if await coordinator.labHasCompletedWelcomeHandshake() { break }
        await Task.yield()
    }
    try await connectFinished
    #expect(await coordinator.labHasCompletedWelcomeHandshake())
    #expect(store.snapshot.welcome?.header.requestID != "stale-previous-hello-request")
    _ = directory
}

@Test @MainActor func disconnectDuringHandshakeDoesNotCommitActive() async throws {
    let (hub, coordinator, store, _, now) = try makeHandshakeLab()
    hub.labHandshakeOmitSessionLeaseGrant = true
    async let connectFinished: Void = coordinator.connect()
    for _ in 0..<64 {
        while (try? await hub.runOnceIfPending(now: now)) == true {}
        if coordinator.pendingHandshakeWelcomeForTest != nil { break }
        await Task.yield()
    }
    await coordinator.disconnect()
    do {
        try await connectFinished
        Issue.record("expected superseded handshake failure")
    } catch ArcSessionError.signalingHandshakeFailed(let code) {
        #expect(code == "handshake.superseded")
    } catch {
        Issue.record("unexpected: \(error)")
    }
    #expect(store.snapshot.phase == .disconnected)
    #expect(store.snapshot.sessionLeaseToken == nil)
}

@MainActor
private func makeHandshakeLab() throws -> (
    MockArcCommandHub,
    ArcSessionCoordinator,
    ArcSessionStateStore,
    ArcDirectoryStore,
    Date
) {
    let welcomeData = try loadHandshakeFixture()
    guard case .hubWelcome(let template) = try ArcCommandMessageCodec.parse(data: welcomeData) else {
        throw NSError(domain: "handshake", code: 1)
    }
    let hub = MockArcCommandHub(
        welcomeTemplate: template,
        initialChannelStates: ["site_27175.main": .online],
        sessionGrantScopes: [.monitor, .directoryRead, .pttRequest]
    )
    let transport = InMemorySignalingTransport(link: hub.link, role: .client)
    let discovery = StaticDiscoveryClient(
        document: HubDiscoveryDocument(
            hubID: template.hubID,
            signalingURL: URL(string: "wss://mock.local/signaling")!,
            oidcIssuer: URL(string: "https://auth.example-club/realms/mor")!
        )
    )
    let store = ArcSessionStateStore()
    let directory = ArcDirectoryStore()
    let now = ArcCommandDates.parse("2026-12-14T20:01:00Z")!
    let coordinator = ArcSessionCoordinator(
        configuration: ArcSessionConfiguration(
            hubBaseURL: URL(string: "https://hub.example-club")!,
            selectedHubID: template.hubID,
            clientInstallID: "d4e5f60718293a4b5c6d7e8f901234ab",
            sessionBootID: "handshake-boot-000000000001",
            oidc: OIDCConfiguration(
                issuer: URL(string: "https://auth.example-club/realms/mor")!,
                clientID: "arc-command-ios",
                redirectURI: URL(string: "com.mor.arccommand:/oauth")!
            )
        ),
        store: store,
        directoryStore: directory,
        discovery: discovery,
        signaling: transport,
        now: { now },
        scheduleDelay: { _ in },
        signalingHandshakeTimeoutSeconds: 0.25
    )
    return (hub, coordinator, store, directory, now)
}

private func loadHandshakeFixture() throws -> Data {
    guard let url = Bundle.module.url(
        forResource: "arc_command_hub_welcome",
        withExtension: "json",
        subdirectory: "Fixtures"
    ) else {
        throw NSError(domain: "handshake", code: 2)
    }
    return try Data(contentsOf: url)
}