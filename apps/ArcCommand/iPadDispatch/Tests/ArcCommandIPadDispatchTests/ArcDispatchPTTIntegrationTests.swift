import Foundation
import Testing
@testable import ArcCommandIPadDispatch
@testable import ArcCommandSDK

@Test @MainActor func mockHubPTTGrantRequiredBeforeConfirmedTile() async throws {
    let welcomeData = try loadHubWelcomeFixture()
    guard case .hubWelcome(let template) = try ArcCommandMessageCodec.parse(data: welcomeData) else {
        Issue.record("bad welcome fixture")
        return
    }

    let hub = MockArcCommandHub(
        welcomeTemplate: template,
        initialChannelStates: ["site_27175.main": .online],
        sessionGrantScopes: [.monitor, .directoryRead, .pttRequest]
    )
    let clientTransport = InMemorySignalingTransport(link: hub.link, role: .client)
    let discovery = StaticDiscoveryClient(
        document: HubDiscoveryDocument(
            hubID: template.hubID,
            signalingURL: URL(string: "wss://mock.local/signaling")!,
            oidcIssuer: URL(string: "https://auth.example-club/realms/mor")!
        )
    )
    let sessionStore = ArcSessionStateStore()
    let directoryStore = ArcDirectoryStore()
    let contractNow = ISO8601DateFormatter().date(from: "2026-12-14T20:01:00Z")!
    let coordinator = ArcSessionCoordinator(
        configuration: ArcSessionConfiguration(
            hubBaseURL: URL(string: "https://hub.example-club")!,
            selectedHubID: template.hubID,
            clientInstallID: "d4e5f60718293a4b5c6d7e8f901234ab",
            deviceModel: "iPad14,1",
            sessionBootID: "sessboot0000000000000000000001",
            oidc: OIDCConfiguration(
                issuer: URL(string: "https://auth.example-club/realms/mor")!,
                clientID: "arc-command-ios",
                redirectURI: URL(string: "com.mor.arccommand:/oauth")!
            )
        ),
        store: sessionStore,
        directoryStore: directoryStore,
        discovery: discovery,
        signaling: clientTransport,
        now: { contractNow }
    )
    let model = ArcDispatchConsoleModel(sessionStore: sessionStore, directoryStore: directoryStore)
    let ptt = ArcDispatchPTTInteractor(
        coordinator: coordinator,
        directoryStore: directoryStore,
        sessionStore: sessionStore,
        now: { contractNow }
    )

    async let connectResult: Void = coordinator.connect()
    for _ in 0..<80 {
        _ = try await hub.runOnce(now: contractNow)
        if sessionStore.snapshot.sessionLeaseToken != nil { break }
        try await Task.sleep(for: .milliseconds(5))
    }
    try await connectResult
    for _ in 0..<40 {
        _ = try await hub.runOnce(now: contractNow)
        do {
            try await coordinator.ingestInbound()
        } catch ArcSessionError.transportTimeout {
            continue
        }
        if !directoryStore.channels.isEmpty { break }
    }

    _ = await coordinator.setTransmitDestination("site_27175.main")
    model.setObservedActivity(.transmittingConfirmed, for: "site_27175.main")

    let beforeGrant = model.channelFixtures().first { $0.id == "site_27175.main" }
    #expect(beforeGrant?.activity != .transmittingConfirmed)

    // Pump hub concurrently so tx.request is answered while beginHold awaits inbound.
    async let holdDone: Void = ptt.beginHold()
    for _ in 0..<80 {
        _ = try await hub.runOnce(now: contractNow)
        if case .granted = sessionStore.snapshot.ptt { break }
        try await Task.sleep(for: .milliseconds(5))
    }
    await holdDone
    // Leftover inbound from connect may satisfy requestPTT before the grant; drain until granted.
    for _ in 0..<40 {
        if case .granted = sessionStore.snapshot.ptt { break }
        _ = try await hub.runOnce(now: contractNow)
        do {
            try await coordinator.ingestInbound()
        } catch ArcSessionError.transportTimeout {
            try await Task.sleep(for: .milliseconds(5))
            continue
        }
    }

    let afterGrant = model.channelFixtures().first { $0.id == "site_27175.main" }
    #expect(afterGrant?.activity == .transmittingConfirmed)
}

private func loadHubWelcomeFixture() throws -> Data {
    guard let url = Bundle.module.url(
        forResource: "arc_command_hub_welcome",
        withExtension: "json",
        subdirectory: "Fixtures"
    ) else {
        throw NSError(domain: "ArcCommandIPadDispatchTests", code: 1)
    }
    return try Data(contentsOf: url)
}