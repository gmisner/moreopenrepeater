import Foundation

/// Switch/logout helpers — wipe credentials, keep profile config (ADR 0019).
public struct ProfileSessionLifecycle: Sendable {
    public var refreshStore: KeychainRefreshTokenStore

    public init(refreshStore: KeychainRefreshTokenStore = KeychainRefreshTokenStore()) {
        self.refreshStore = refreshStore
    }

    public func logout(profileID: String, credentials: SessionCredentialVault, pending: OIDCPendingAuthorizationStore) async {
        pending.cancel()
        credentials.wipe()
        refreshStore.deleteRefreshToken(profileID: profileID)
    }

    public func switchProfile(
        fromProfileID: String,
        credentials: SessionCredentialVault,
        pending: OIDCPendingAuthorizationStore
    ) async {
        await logout(profileID: fromProfileID, credentials: credentials, pending: pending)
    }
}