import Foundation
import Testing
@testable import ArcCommandSDK

@Suite(.serialized)
enum SessionCoordinatorHandshakeTestsSuite {
    @Test(.timeLimit(.minutes(1)))
    @MainActor
    static func signalingHandshakeRequiresInitialLeaseMatchingHello() async throws {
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

    @Test(.timeLimit(.minutes(1)))
    @MainActor
    static func signalingHandshakeRejectsStaleSessionLease() async throws {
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

    @Test(.timeLimit(.minutes(1)))
    @MainActor
    static func signalingHandshakeFailsOnTerminalLeaseDenied() async throws {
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

    @Test(.timeLimit(.minutes(1)))
    @MainActor
    static func signalingHandshakeFailsWhenLeaseMissing() async throws {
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

    @Test(.timeLimit(.minutes(1)))
    @MainActor
    static func parallelDrainIgnoredDuringHandshake() async throws {
        let (hub, coordinator, store, directory, now) = try makeHandshakeLab()
        hub.labHandshakeEmitStaleLeaseBeforeCurrent = true
        let leaseGate = LabHandshakeLeaseHoldGate()
        hub.labHandshakeLeaseHoldGate = leaseGate
        let connectTask = Task { @MainActor in
            try await coordinator.connect()
        }
        try await pumpHubUntilLeaseHold(hub: hub, gate: leaseGate, now: now)
        try? await coordinator.drainAvailableInbound()
        try await hub.labDeliverDeferredInitialSessionLeaseGrant(now: now)
        try await LabSignalingHandshakePump.step(hub: hub, coordinator: coordinator, now: now)
        try await connectTask.value
        #expect(await coordinator.labHasCompletedWelcomeHandshake())
        #expect(store.snapshot.welcome?.header.requestID != "stale-previous-hello-request")
    }

    @Test(.timeLimit(.minutes(1)))
    @MainActor
    static func supersededHandshakeFailureDisconnectsSignalingOnlyOnce() async throws {
        let disconnectCounter = DisconnectCounterBox()
        let (hub, coordinator, store, _, now) = try makeHandshakeLab(
            onSignalingDisconnect: { await disconnectCounter.bump() }
        )
        let leaseGate = LabHandshakeLeaseHoldGate()
        hub.labHandshakeLeaseHoldGate = leaseGate
        let connectTask = Task { @MainActor in
            try await coordinator.connect()
        }
        try await pumpHubUntilLeaseHold(hub: hub, gate: leaseGate, now: now)
        for _ in 0..<80 {
            if store.snapshot.phase == .awaitingWelcome { break }
            try await Task.sleep(for: .milliseconds(2))
        }
        #expect(store.snapshot.phase == .awaitingWelcome)
        let disconnectsBeforeUserCancel = await disconnectCounter.count
        await coordinator.disconnect()
        do {
            try await connectTask.value
            Issue.record("expected superseded handshake failure")
        } catch ArcSessionError.signalingHandshakeFailed(let code) {
            #expect(code == "handshake.superseded")
        }
        #expect(await disconnectCounter.count == disconnectsBeforeUserCancel + 1)
        _ = store
    }

    @Test(.timeLimit(.minutes(1)))
    @MainActor
    static func disconnectDuringHandshakeDoesNotCommitActive() async throws {
        let (hub, coordinator, store, _, now) = try makeHandshakeLab()
        let leaseGate = LabHandshakeLeaseHoldGate()
        hub.labHandshakeLeaseHoldGate = leaseGate
        let connectTask = Task { @MainActor in
            try await coordinator.connect()
        }
        try await pumpHubUntilLeaseHold(hub: hub, gate: leaseGate, now: now)
        await coordinator.disconnect()
        do {
            try await connectTask.value
            Issue.record("expected superseded handshake failure")
        } catch ArcSessionError.signalingHandshakeFailed(let code) {
            #expect(code == "handshake.superseded")
        } catch {
            Issue.record("unexpected: \(error)")
        }
        #expect(store.snapshot.phase == .disconnected)
        #expect(store.snapshot.sessionLeaseToken == nil)
        try? await hub.labDeliverDeferredInitialSessionLeaseGrant(now: now)
    }

    @Test(.timeLimit(.minutes(1)))
    @MainActor
    static func disconnectDuringMediaNegotiateDoesNotCommitWelcome() async throws {
        let mediaGate = LabGatedMediaNegotiator.MediaGate()
        let (hub, coordinator, store, _, now) = try makeHandshakeLab(
            media: LabGatedMediaNegotiator(gate: mediaGate)
        )
        async let connectFinished: Void = coordinator.connect()
        try await pumpHubUntilMediaSuspended(
            hub: hub,
            gate: mediaGate,
            now: now
        )
        #expect(coordinator.pendingHandshakeWelcomeForTest == nil)
        await coordinator.disconnect()
        await mediaGate.resume()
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
        #expect(store.snapshot.welcome == nil)
    }
}

private actor DisconnectCounterBox {
    var count = 0
    func bump() { count += 1 }
}

private final class DisconnectCountingSignalingTransport: ArcSignalingTransport, ArcSignalingBufferedTransport,
    @unchecked Sendable
{
    private let inner: InMemorySignalingTransport
    private let onDisconnect: @Sendable () async -> Void

    init(
        link: InMemorySignalingLink,
        role: InMemorySignalingTransport.Role,
        onDisconnect: @escaping @Sendable () async -> Void
    ) {
        self.inner = InMemorySignalingTransport(link: link, role: role)
        self.onDisconnect = onDisconnect
    }

    func connect(url: URL, options: ArcSignalingConnectOptions) async throws {
        try await inner.connect(url: url, options: options)
    }

    func send(_ data: Data) async throws {
        try await inner.send(data)
    }

    func receive() async throws -> Data {
        try await inner.receive()
    }

    func disconnect() async {
        await onDisconnect()
        await inner.disconnect()
    }

    func receiveNonblocking() async -> Data? {
        await inner.receiveNonblocking()
    }
}

@MainActor
private func makeHandshakeLab(
    media: ArcMediaNegotiator = MockMediaNegotiator(),
    onSignalingDisconnect: (@Sendable () async -> Void)? = nil
) throws -> (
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
    let transport: ArcSignalingTransport
    if let onSignalingDisconnect {
        transport = DisconnectCountingSignalingTransport(
            link: hub.link,
            role: .client,
            onDisconnect: onSignalingDisconnect
        )
    } else {
        transport = InMemorySignalingTransport(link: hub.link, role: .client)
    }
    let discovery = StaticDiscoveryClient(
        document: HubDiscoveryDocument(
            hubID: template.hubID,
            signalingURL: URL(string: "wss://hub.example-club/signaling")!,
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
        media: media,
        now: { now },
        scheduleDelay: { interval in
            await handshakeLabWallSleep(seconds: interval)
        },
        signalingHandshakeTimeoutSeconds: 0.25
    )
    return (hub, coordinator, store, directory, now)
}

@MainActor
private func pumpHubUntilLeaseHold(
    hub: MockArcCommandHub,
    gate: LabHandshakeLeaseHoldGate,
    now: Date,
    maxSteps: Int = 64
) async throws {
    try await withThrowingTaskGroup(of: Void.self) { group in
        group.addTask {
            await gate.waitUntilHoldPoint()
        }
        group.addTask {
            try await spinHandshakeHubUntilLeaseHold(
                hub: hub,
                gate: gate,
                now: now,
                maxSteps: maxSteps
            )
        }
        _ = try await group.next()
        group.cancelAll()
    }
}

@MainActor
private func pumpHubUntilMediaSuspended(
    hub: MockArcCommandHub,
    gate: LabGatedMediaNegotiator.MediaGate,
    now: Date,
    maxSteps: Int = LabSignalingHandshakePump.defaultMaxSteps
) async throws {
    try await withThrowingTaskGroup(of: Void.self) { group in
        group.addTask {
            await gate.waitUntilSuspended()
        }
        group.addTask {
            try await spinHandshakeHubUntilMediaSuspended(
                hub: hub,
                gate: gate,
                now: now,
                maxSteps: maxSteps
            )
        }
        _ = try await group.next()
        group.cancelAll()
    }
}

/// Hub outbound only — `drainAvailableInbound` is inert during handshake ingress.
@MainActor
private func spinHandshakeHubUntilLeaseHold(
    hub: MockArcCommandHub,
    gate: LabHandshakeLeaseHoldGate,
    now: Date,
    maxSteps: Int
) async throws {
    for _ in 0..<maxSteps {
        if await gate.holdPointReached { return }
        try await LabSignalingHandshakePump.stepHubOnly(hub: hub, now: now)
        await Task.yield()
        await Task.yield()
    }
    if await gate.holdPointReached { return }
    Issue.record("hub never reached lease hold point")
    throw ArcSessionError.transportTimeout
}

@MainActor
private func spinHandshakeHubUntilMediaSuspended(
    hub: MockArcCommandHub,
    gate: LabGatedMediaNegotiator.MediaGate,
    now: Date,
    maxSteps: Int
) async throws {
    for _ in 0..<maxSteps {
        if await gate.negotiationSuspended { return }
        try await LabSignalingHandshakePump.stepHubOnly(hub: hub, now: now)
        await Task.yield()
        await Task.yield()
    }
    if await gate.negotiationSuspended { return }
    Issue.record("media negotiator never suspended")
    throw ArcSessionError.transportTimeout
}

private func handshakeLabWallSleep(seconds: TimeInterval) async {
    guard seconds > 0 else { return }
    try? await Task.sleep(nanoseconds: UInt64(seconds * 1_000_000_000))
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