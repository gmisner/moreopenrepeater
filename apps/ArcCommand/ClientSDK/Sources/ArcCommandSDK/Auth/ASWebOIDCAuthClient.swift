#if os(iOS)
import AuthenticationServices
import Foundation

/// Device integration seam for OIDC + PKCE (#525). Lab/simulator builds use `LabOIDCAuthClient`.
@MainActor
public final class ASWebOIDCAuthClient: NSObject, ASWebAuthenticationPresentationContextProviding {
    public var redirectScheme: String
    private var pending: OIDCPendingAuthorizationStore

    public init(redirectScheme: String = "com.mor.arccommand", pending: OIDCPendingAuthorizationStore = OIDCPendingAuthorizationStore()) {
        self.redirectScheme = redirectScheme
        self.pending = pending
    }

    public func presentationAnchor(for session: ASWebAuthenticationSession) -> ASPresentationAnchor {
        ASPresentationAnchor()
    }
}
#endif