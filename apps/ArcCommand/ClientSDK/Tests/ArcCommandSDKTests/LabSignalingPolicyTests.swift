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