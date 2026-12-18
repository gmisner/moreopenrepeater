import Foundation

public struct HubDiscoveryDocument: Sendable, Hashable {
    public var hubID: String
    public var signalingURL: URL
    public var oidcIssuer: URL
    public var resourceAudience: String?

    public init(hubID: String, signalingURL: URL, oidcIssuer: URL, resourceAudience: String? = nil) {
        self.hubID = hubID
        self.signalingURL = signalingURL
        self.oidcIssuer = oidcIssuer
        self.resourceAudience = resourceAudience
    }
}

public protocol HTTPSDiscoveryClient: Sendable {
    func fetchDiscovery(baseURL: URL) async throws -> HubDiscoveryDocument
}

public struct ArcSignalingConnectOptions: Sendable, Hashable {
    public var bearerAuthorization: String?
    /// Selected profile + discovery trust checks completed before Bearer is attached (#597).
    public var profileAuthorized: Bool

    public init(bearerAuthorization: String? = nil, profileAuthorized: Bool = false) {
        self.bearerAuthorization = bearerAuthorization
        self.profileAuthorized = profileAuthorized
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