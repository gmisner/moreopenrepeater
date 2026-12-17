import Foundation
import Testing
@testable import ArcCommandSDK

@Test @MainActor func mockHubSessionConnectAndPTTGrant() async throws {
    let welcomeData = try loadFixture("arc_command_hub_welcome.json")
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
    let store = ArcSessionStateStore()
    let directoryStore = ArcDirectoryStore()
    let config = ArcSessionConfiguration(
        hubBaseURL: URL(string: "https://hub.example-club")!,
        selectedHubID: template.hubID,
        clientInstallID: "d4e5f60718293a4b5c6d7e8f901234ab",
        sessionBootID: "sessboot0000000000000000000001",
        oidc: OIDCConfiguration(
            issuer: URL(string: "https://auth.example-club/realms/mor")!,
            clientID: "arc-command-ios",
            redirectURI: URL(string: "com.mor.arccommand:/oauth")!
        )
    )
    let coordinator = ArcSessionCoordinator(
        configuration: config,
        store: store,
        directoryStore: directoryStore,
        discovery: discovery,
        signaling: clientTransport,
        now: { ArcCommandDates.parse("2026-12-14T20:01:00Z")! },
        scheduleDelay: { _ in },
        signalingHandshakeTimeoutSeconds: 0.25
    )

    let now = ArcCommandDates.parse("2026-12-14T20:01:00Z")!
    try await LabSignalingTestPump.connectSession(
        hub: hub,
        coordinator: coordinator,
        store: store,
        directoryStore: directoryStore,
        now: now
    )

    #expect(store.snapshot.phase == .active)
    #expect(store.snapshot.sessionLeaseToken?.hasPrefix("lease_token_") == true)
    #expect(store.snapshot.ptt == .idle)

    try await coordinator.requestPTT(
        channelID: "site_27175.main",
        idempotencyKey: "ptt-hold-2026-12-14T20:01:00Z-gearm",
        wireNonce: "nonce001122334455"
    )
    try await LabSignalingTestPump.pumpUntil(hub: hub, coordinator: coordinator, now: now) {
        if case .granted = store.snapshot.ptt { return true }
        return false
    }

    if case .granted = store.snapshot.ptt {
        // ok
    } else {
        Issue.record("expected granted PTT after core grant simulation")
    }
}

@Test @MainActor func reconnectDoesNotRestoreTx() async throws {
    let welcomeData = try loadFixture("arc_command_hub_welcome.json")
    guard case .hubWelcome(let template) = try ArcCommandMessageCodec.parse(data: welcomeData) else { return }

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
    let store = ArcSessionStateStore()
    let directoryStore = ArcDirectoryStore()
    let contractInstant = ArcCommandDates.parse("2026-12-14T20:01:00Z")!
    let config = ArcSessionConfiguration(
        hubBaseURL: URL(string: "https://hub.example-club")!,
        selectedHubID: template.hubID,
        clientInstallID: "d4e5f60718293a4b5c6d7e8f901234ab",
        sessionBootID: "sessboot0000000000000000000001",
        oidc: OIDCConfiguration(
            issuer: URL(string: "https://auth.example-club/realms/mor")!,
            clientID: "arc-command-ios",
            redirectURI: URL(string: "com.mor.arccommand:/oauth")!
        )
    )
    let coordinator = ArcSessionCoordinator(
        configuration: config,
        store: store,
        directoryStore: directoryStore,
        discovery: discovery,
        signaling: clientTransport,
        now: { contractInstant },
        scheduleDelay: { _ in },
        signalingHandshakeTimeoutSeconds: 0.25
    )

    try await LabSignalingTestPump.connectSession(
        hub: hub,
        coordinator: coordinator,
        store: store,
        directoryStore: directoryStore,
        now: contractInstant
    )

    try await coordinator.requestPTT(
        channelID: "site_27175.main",
        idempotencyKey: "ptt-hold-key-reconnect",
        wireNonce: "nonce_reconnect_01"
    )
    try await LabSignalingTestPump.pumpUntil(hub: hub, coordinator: coordinator, now: contractInstant) {
        store.snapshot.ptt != .idle
    }
    #expect(store.snapshot.ptt != .idle)

    let affinity = store.snapshot.sessionAffinityID

    try await LabSignalingTestPump.reconnectSession(
        hub: hub,
        coordinator: coordinator,
        store: store,
        directoryStore: directoryStore,
        sessionAffinityHint: affinity,
        now: contractInstant
    )

    #expect(store.snapshot.ptt == .idle)
    #expect(coordinator.configuration.sessionAffinityHint == affinity)
}

private func loadFixture(_ name: String) throws -> Data {
    let base = name.replacingOccurrences(of: ".json", with: "")
    guard let url = Bundle.module.url(forResource: base, withExtension: "json", subdirectory: "Fixtures") else {
        throw NSError(domain: "ArcCommandSDKTests", code: 1)
    }
    return try Data(contentsOf: url)
}