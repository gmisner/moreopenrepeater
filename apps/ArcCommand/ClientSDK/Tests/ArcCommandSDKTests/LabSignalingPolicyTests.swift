import Foundation
import Testing
@testable import ArcCommandSDK

@Test func signalingPolicyRejectsUnoptedClearWebSocket() throws {
    let policy = ArcSignalingConnectionPolicy(
        hubBaseURL: URL(string: "http://127.0.0.1:9281")!,
        allowLoopbackClearWebSocket: false,
        syntheticTestCredentials: true
    )
    let url = URL(string: "ws://127.0.0.1:9281/signaling")!
    #expect(throws: ArcSignalingTransportError.clearWebSocketNotOptIn) {
        try policy.validateSignalingEndpoint(url)
    }
}

@Test func signalingPolicyRejectsRemoteClearWebSocket() throws {
    let policy = ArcSignalingConnectionPolicy(
        hubBaseURL: URL(string: "http://192.168.1.55:9281")!,
        allowLoopbackClearWebSocket: true,
        syntheticTestCredentials: true
    )
    let url = URL(string: "ws://192.168.1.55:9281/signaling")!
    #expect(throws: ArcSignalingTransportError.clearWebSocketNotLoopback) {
        try policy.validateSignalingEndpoint(url)
    }
}

@Test func signalingPolicyRejectsSignalingOriginMismatch() throws {
    let policy = ArcSignalingConnectionPolicy(
        hubBaseURL: URL(string: "https://hub.lab.mor")!,
        pinnedCAData: Data("dummy".utf8),
        allowLoopbackClearWebSocket: true,
        syntheticTestCredentials: true
    )
    let url = URL(string: "wss://evil.example/signaling")!
    #expect(throws: ArcSignalingTransportError.signalingOriginMismatch) {
        try policy.validateSignalingEndpoint(url)
    }
}

@Test func signalingPolicyRequiresPinForWss() throws {
    let policy = ArcSignalingConnectionPolicy(
        hubBaseURL: URL(string: "https://127.0.0.1:9443")!,
        pinnedCAData: nil,
        allowLoopbackClearWebSocket: true,
        syntheticTestCredentials: true
    )
    let url = URL(string: "wss://127.0.0.1:9443/signaling")!
    #expect(throws: ArcSignalingTransportError.tlsPinningRequired) {
        try policy.validateSignalingEndpoint(url)
    }
}

@Test func redirectPolicyRejectsUnapprovedURI() {
    let redirect = URL(string: "https://evil.example/oauth/capture")!
    #expect(ArcSignalingConnectionPolicy.redirectURIApproved(redirect) == false)
    #expect(ArcSignalingConnectionPolicy.redirectURIApproved(URL(string: "com.mor.arccommand:/oauth")!) == true)
    #expect(ArcSignalingConnectionPolicy.redirectURIApproved(URL(string: "com.mor.arccommand:/oauth/extra")!) == false)
}

@Test func loopbackPolicyRejectsNonLoopbackIPv4Suffix() {
    #expect(ArcSignalingConnectionPolicy.isLoopbackHost("127.0.0.1.evil.com") == false)
}

@Test func loopbackPolicyRejectsMappedIPv6LoopbackSpellings() {
    #expect(ArcSignalingConnectionPolicy.isLoopbackHost("::ffff:127.0.0.1") == false)
    #expect(ArcSignalingConnectionPolicy.isLoopbackHost("::ffff:7f00:1") == false)
}

@Test func loopbackPolicyRejectsNoncanonicalIPv4LeadingZeros() {
    #expect(ArcSignalingConnectionPolicy.isLoopbackHost("127.01.0.1") == false)
    #expect(ArcSignalingConnectionPolicy.isLoopbackHost("127.0.0.01") == false)
}

@Test func loopbackPolicyAcceptsStrictLoopbackLiterals() {
    #expect(ArcSignalingConnectionPolicy.isLoopbackHost("127.0.0.1") == true)
    #expect(ArcSignalingConnectionPolicy.isLoopbackHost("localhost") == true)
    #expect(ArcSignalingConnectionPolicy.isLoopbackHost("[::1]") == true)
}

@Test func signalingPolicyRejectsSignalingPortMismatch() throws {
    let policy = ArcSignalingConnectionPolicy(
        hubBaseURL: URL(string: "http://127.0.0.1:9281")!,
        allowLoopbackClearWebSocket: true,
        syntheticTestCredentials: true
    )
    let url = URL(string: "ws://127.0.0.1:9999/signaling")!
    #expect(throws: ArcSignalingTransportError.signalingOriginMismatch) {
        try policy.validateSignalingEndpoint(url)
    }
}

@Test func signalingPolicyHonorsApprovedSeparateSignalingPort() throws {
    let policy = ArcSignalingConnectionPolicy(
        hubBaseURL: URL(string: "http://127.0.0.1:9281")!,
        approvedSignalingPort: 9443,
        allowLoopbackClearWebSocket: true,
        syntheticTestCredentials: true
    )
    let ok = URL(string: "ws://127.0.0.1:9443/signaling")!
    try policy.validateApprovedSignalingAuthority(ok)
    let bad = URL(string: "ws://127.0.0.1:9281/signaling")!
    #expect(throws: ArcSignalingTransportError.signalingOriginMismatch) {
        try policy.validateApprovedSignalingAuthority(bad)
    }
}

@Test @MainActor func connectRejectsDiscoveryAudienceMismatch() async throws {
    let issuer = URL(string: "https://auth.example-club/realms/mor")!
    let signaling = URL(string: "ws://127.0.0.1:9281/signaling")!
    let transport = InMemorySignalingTransport(link: InMemorySignalingLink(), role: .client)
    let coordinator = ArcSessionCoordinator(
        configuration: ArcSessionConfiguration(
            hubBaseURL: URL(string: "http://127.0.0.1:9281")!,
            selectedHubID: "hub_dispatch_1",
            clientInstallID: "install",
            sessionBootID: "boot-audience-gate",
            oidc: OIDCConfiguration(
                issuer: issuer,
                clientID: "arc",
                redirectURI: URL(string: "com.mor.arccommand:/oauth")!
            ),
            resourceAudience: "hub://hub_dispatch_1"
        ),
        store: ArcSessionStateStore(),
        directoryStore: ArcDirectoryStore(),
        discovery: StaticDiscoveryClient(
            document: HubDiscoveryDocument(
                hubID: "hub_dispatch_1",
                signalingURL: signaling,
                oidcIssuer: issuer,
                resourceAudience: "hub://other"
            )
        ),
        signaling: transport,
        auth: LabOIDCAuthClient()
    )
    do {
        try await coordinator.connect()
        Issue.record("expected auth failure on audience mismatch")
    } catch ArcSessionError.authFailed {
        #expect(Bool(true))
    }
}

@Test func webSocketTransportRejectsBearerWhenProfileUnauthorized() async throws {
    let policy = ArcSignalingConnectionPolicy(
        hubBaseURL: URL(string: "http://127.0.0.1:1")!,
        allowLoopbackClearWebSocket: true,
        syntheticTestCredentials: true
    )
    let transport = ArcWebSocketSignalingTransport(policy: policy)
    let url = URL(string: "ws://127.0.0.1:1/signaling")!
    do {
        try await transport.connect(
            url: url,
            options: ArcSignalingConnectOptions(
                bearerAuthorization: "Bearer synthetic",
                profileAuthorized: false
            )
        )
        Issue.record("expected profile gate to reject Bearer before connect")
    } catch ArcSessionError.authFailed {
        #expect(Bool(true))
    }
}