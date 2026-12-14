import Foundation

public struct HubDiscoveryDocument: Sendable, Hashable {
    public var hubID: String
    public var signalingURL: URL
    public var oidcIssuer: URL

    public init(hubID: String, signalingURL: URL, oidcIssuer: URL) {
        self.hubID = hubID
        self.signalingURL = signalingURL
        self.oidcIssuer = oidcIssuer
    }
}

public protocol HTTPSDiscoveryClient: Sendable {
    func fetchDiscovery(baseURL: URL) async throws -> HubDiscoveryDocument
}

public struct ArcSignalingConnectOptions: Sendable, Hashable {
    public var bearerAuthorization: String?

    public init(bearerAuthorization: String? = nil) {
        self.bearerAuthorization = bearerAuthorization
    }
}

public protocol ArcSignalingTransport: Sendable {
    func connect(url: URL, options: ArcSignalingConnectOptions) async throws
    func send(_ data: Data) async throws
    func receive() async throws -> Data
    func disconnect() async
}

public extension ArcSignalingTransport {
    func connect(url: URL) async throws {
        try await connect(url: url, options: ArcSignalingConnectOptions())
    }
}

public struct MockMediaNegotiationResult: Sendable, Hashable {
    public var profile: MediaProfile
    public var sessionBinding: String
}

/// Lab stub for WebRTC offer/answer binding to WSS session (#529 for production).
public protocol ArcMediaNegotiator: Sendable {
    func negotiate(offer: MediaOffer, profile: MediaProfile, sessionBinding: String) async throws -> MockMediaNegotiationResult
}

public struct MockMediaNegotiator: ArcMediaNegotiator {
    public init() {}

    public func negotiate(offer: MediaOffer, profile: MediaProfile, sessionBinding: String) async throws -> MockMediaNegotiationResult {
        try ArcCommandPolicy.rejectQuicIfSelected(offer.mediaTransport)
        return MockMediaNegotiationResult(profile: profile, sessionBinding: sessionBinding)
    }
}