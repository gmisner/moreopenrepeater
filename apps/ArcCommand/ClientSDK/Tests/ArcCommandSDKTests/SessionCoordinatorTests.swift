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
        now: { ArcCommandDates.parse("2026-12-14T20:01:00Z")! }
    )

    async let connectResult: Void = coordinator.connect()
    let now = ArcCommandDates.parse("2026-12-14T20:01:00Z")!
    for _ in 0..<80 {
        _ = try await hub.runOnce(now: now)
        if store.snapshot.sessionLeaseToken != nil { break }
        try await Task.sleep(for: .milliseconds(5))
    }
    try await connectResult

    #expect(store.snapshot.phase == .active)
    #expect(store.snapshot.sessionLeaseToken == "lease_token_abc123def456ghi789")
    #expect(store.snapshot.ptt == .idle)

    try await coordinator.requestPTT(
        channelID: "site_27175.main",
        idempotencyKey: "ptt-hold-2026-12-14T20:01:00Z-gearm",
        wireNonce: "nonce001122334455"
    )
    _ = try await hub.runOnce(now: ISO8601DateFormatter().date(from: "2026-12-14T20:01:00Z")!)
    try await coordinator.ingestInbound()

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
    var config = ArcSessionConfiguration(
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
        now: { contractInstant }
    )

    async let connectResult: Void = coordinator.connect()
    for _ in 0..<80 {
        _ = try await hub.runOnce(now: contractInstant)
        if store.snapshot.sessionLeaseToken != nil { break }
        try await Task.sleep(for: .milliseconds(5))
    }
    try await connectResult

    try await coordinator.requestPTT(
        channelID: "site_27175.main",
        idempotencyKey: "ptt-hold-key-reconnect",
        wireNonce: "nonce_reconnect_01"
    )
    _ = try await hub.runOnce(now: contractInstant)
    try await coordinator.ingestInbound()
    #expect(store.snapshot.ptt != .idle)

    let affinity = store.snapshot.sessionAffinityID

    async let reconnectResult: Void = coordinator.reconnect(sessionAffinityHint: affinity)
    for _ in 0..<80 {
        _ = try await hub.runOnce(now: contractInstant)
        if store.snapshot.sessionLeaseToken != nil, store.snapshot.ptt == .idle { break }
        try await Task.sleep(for: .milliseconds(5))
    }
    try await reconnectResult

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