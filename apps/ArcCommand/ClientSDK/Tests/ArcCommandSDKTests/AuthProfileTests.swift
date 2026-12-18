import Foundation
import Testing
@testable import ArcCommandSDK

@Test func networkProfileRoundTripJSON() throws {
    let profile = NetworkProfile(
        id: "lab-club",
        name: "Lab dispatch",
        hubBaseURL: URL(string: "https://hub.lab.mor")!,
        expectedHubID: "hub_dispatch_1",
        oidcIssuer: URL(string: "https://auth.lab.mor/realms/arc")!,
        resourceAudience: "hub://hub_dispatch_1",
        publicClientID: "arc-command-ios"
    )
    let data = try JSONEncoder().encode(profile)
    let decoded = try JSONDecoder().decode(NetworkProfile.self, from: data)
    #expect(decoded.id == profile.id)
    #expect(decoded.resourceAudience == profile.resourceAudience)
}

@Test @MainActor func sessionConnectSendsBearerAuthorization() async throws {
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
            signalingURL: URL(string: "wss://hub.example-club/signaling")!,
            oidcIssuer: URL(string: "https://auth.example-club/realms/mor")!
        )
    )
    let store = ArcSessionStateStore()
    let directoryStore = ArcDirectoryStore()
    let labToken = "lab-bearer-token-abc"
    let config = ArcSessionConfiguration(
        hubBaseURL: URL(string: "https://hub.example-club")!,
        selectedHubID: template.hubID,
        clientInstallID: "d4e5f60718293a4b5c6d7e8f901234ab",
        sessionBootID: "sessboot0000000000000000000001",
        oidc: OIDCConfiguration(
            issuer: URL(string: "https://auth.example-club/realms/mor")!,
            clientID: "arc-command-ios",
            redirectURI: URL(string: "com.mor.arccommand:/oauth")!
        ),
        profileID: "profile_lab"
    )
    let coordinator = ArcSessionCoordinator(
        configuration: config,
        store: store,
        directoryStore: directoryStore,
        discovery: discovery,
        signaling: clientTransport,
        auth: LabOIDCAuthClient(accessToken: labToken),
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

    #expect(clientTransport.lastBearerAuthorization == "Bearer \(labToken)")
}

@Test func logoutWipesMemoryCredentials() async throws {
    let vault = SessionCredentialVault()
    let pending = OIDCPendingAuthorizationStore()
    let lifecycle = ProfileSessionLifecycle()
    vault.setAccessSession(accessToken: "secret", expiresIn: 300, idToken: nil, operatorSubject: "op", now: Date())
    await lifecycle.logout(profileID: "p1", credentials: vault, pending: pending)
    #expect(vault.accessTokenValue(now: Date()) == nil)
}

private func loadFixture(_ name: String) throws -> Data {
    let base = name.replacingOccurrences(of: ".json", with: "")
    guard let url = Bundle.module.url(forResource: base, withExtension: "json", subdirectory: "Fixtures") else {
        throw NSError(domain: "ArcCommandSDKTests", code: 1)
    }
    return try Data(contentsOf: url)
}