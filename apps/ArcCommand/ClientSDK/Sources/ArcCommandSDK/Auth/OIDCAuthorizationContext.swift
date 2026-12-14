import Foundation

/// One-use PKCE + state/nonce bound to a profile (ADR 0019).
public struct OIDCAuthorizationContext: Sendable, Hashable {
    public var profileID: String
    public var challenge: PKCEChallenge
    public var state: String
    public var nonce: String
    public var createdAt: Date

    public init(profileID: String, challenge: PKCEChallenge, state: String, nonce: String, createdAt: Date) {
        self.profileID = profileID
        self.challenge = challenge
        self.state = state
        self.nonce = nonce
        self.createdAt = createdAt
    }
}

public enum OIDCPendingStoreError: Error, Sendable {
    case randomnessUnavailable
    case noPendingContext
    case profileMismatch
}

public final class OIDCPendingAuthorizationStore: @unchecked Sendable {
    private let lock = NSLock()
    private var pending: OIDCAuthorizationContext?

    public init() {}

    public func begin(profileID: String, challenge: PKCEChallenge, now: Date) throws -> OIDCAuthorizationContext {
        let state = try OIDCPKCE.randomURLSafeString(byteCount: 16)
        let nonce = try OIDCPKCE.randomURLSafeString(byteCount: 16)
        let ctx = OIDCAuthorizationContext(profileID: profileID, challenge: challenge, state: state, nonce: nonce, createdAt: now)
        lock.lock()
        pending = ctx
        lock.unlock()
        return ctx
    }

    public func consume(profileID: String) throws -> OIDCAuthorizationContext {
        lock.lock()
        defer { lock.unlock() }
        guard let ctx = pending else { throw OIDCPendingStoreError.noPendingContext }
        guard ctx.profileID == profileID else { throw OIDCPendingStoreError.profileMismatch }
        pending = nil
        return ctx
    }

    public func cancel() {
        lock.lock()
        pending = nil
        lock.unlock()
    }
}
