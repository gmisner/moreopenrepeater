import ArcCommandSDK
import Foundation

/// Builds a mock Hub lab session for the operator dashboard (#527).
@MainActor
public enum OperatorLabEnvironment {
    public struct Session {
        public let coordinator: ArcSessionCoordinator
        public let hub: MockArcCommandHub
        public let sessionStore: ArcSessionStateStore
        public let directoryStore: ArcDirectoryStore
    }

    public static func makeConnectedSession(
        grantScopes: Set<LeaseScope> = [.monitor, .directoryRead, .pttRequest],
        welcomeTemplate: HubWelcome,
        now: @escaping @Sendable () -> Date = { Date() }
    ) -> Session {
        let hub = MockArcCommandHub(
            welcomeTemplate: welcomeTemplate,
            initialChannelStates: [
                "site_27175.main": .online,
                "site_27175.ip": .online,
            ],
            sessionGrantScopes: grantScopes
        )
        let transport = InMemorySignalingTransport(link: hub.link, role: .client)
        let discovery = StaticDiscoveryClient(
            document: HubDiscoveryDocument(
                hubID: welcomeTemplate.hubID,
                signalingURL: URL(string: "wss://mock.local/signaling")!,
                oidcIssuer: URL(string: "https://auth.example-club/realms/mor")!
            )
        )
        let sessionStore = ArcSessionStateStore()
        let directoryStore = ArcDirectoryStore()
        let config = ArcSessionConfiguration(
            hubBaseURL: URL(string: "https://hub.example-club")!,
            selectedHubID: welcomeTemplate.hubID,
            clientInstallID: "d4e5f60718293a4b5c6d7e8f901234ab",
            sessionBootID: "sessboot0000000000000000000001",
            oidc: OIDCConfiguration(
                issuer: URL(string: "https://auth.example-club/realms/mor")!,
                clientID: "arc-command-ios",
                redirectURI: URL(string: "com.mor.arccommand:/oauth")!
            ),
            profileID: "lab-operator-profile"
        )
        let coordinator = ArcSessionCoordinator(
            configuration: config,
            store: sessionStore,
            directoryStore: directoryStore,
            discovery: discovery,
            signaling: transport,
            now: now
        )
        return Session(
            coordinator: coordinator,
            hub: hub,
            sessionStore: sessionStore,
            directoryStore: directoryStore
        )
    }

    public static func pumpHub(
        _ hub: MockArcCommandHub,
        coordinator: ArcSessionCoordinator,
        until predicate: @escaping () -> Bool,
        now: Date
    ) async throws {
        for _ in 0..<120 {
            if predicate() { return }
            _ = try await hub.runOnce(now: now)
            try? await coordinator.ingestInbound()
            try await Task.sleep(for: .milliseconds(5))
        }
    }
}