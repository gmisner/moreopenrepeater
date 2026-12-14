import Foundation
import CryptoKit

public struct OIDCConfiguration: Sendable, Hashable {
    public var issuer: URL
    public var clientID: String
    public var redirectURI: URL
    public var scopes: [String]

    public init(issuer: URL, clientID: String, redirectURI: URL, scopes: [String] = ["openid", "profile"]) {
        self.issuer = issuer
        self.clientID = clientID
        self.redirectURI = redirectURI
        self.scopes = scopes
    }
}

public struct OIDCTokenResponse: Sendable, Hashable {
    public var accessToken: String
    public var idToken: String?
    public var expiresIn: TimeInterval
    public var operatorSubject: String?

    public init(accessToken: String, idToken: String?, expiresIn: TimeInterval, operatorSubject: String? = nil) {
        self.accessToken = accessToken
        self.idToken = idToken
        self.expiresIn = expiresIn
        self.operatorSubject = operatorSubject
    }
}

public struct PKCEChallenge: Sendable, Hashable {
    public var verifier: String
    public var challenge: String
    public var method: String = "S256"
}

public enum OIDCAuthError: Error, Sendable {
    case dashboardTokenNotPermitted
    case exchangeFailed
    case invalidConfiguration
}

/// Authorization-code + PKCE S256 (ADR 0018). Production uses ASWebAuthenticationSession (#525).
public protocol OIDCAuthClient: Sendable {
    func makePKCEChallenge() -> PKCEChallenge
    func beginAuthorization(config: OIDCConfiguration, challenge: PKCEChallenge) async throws -> URL
    func exchangeCode(config: OIDCConfiguration, code: String, verifier: String) async throws -> OIDCTokenResponse
}

public struct DefaultOIDCAuthClient: OIDCAuthClient {
    public init() {}

    public func makePKCEChallenge() -> PKCEChallenge {
        let verifier = (try? OIDCPKCE.randomURLSafeString(byteCount: 32)) ?? UUID().uuidString
        let challenge = OIDCPKCE.s256Challenge(verifier: verifier)
        return PKCEChallenge(verifier: verifier, challenge: challenge)
    }

    public func beginAuthorization(config: OIDCConfiguration, challenge: PKCEChallenge) async throws -> URL {
        guard ArcCommandPolicy.clientAuthMethodAllowed(ClientAuthMethod.oidcAuthorizationCodePKCE.rawValue) else {
            throw OIDCAuthError.dashboardTokenNotPermitted
        }
        var components = URLComponents(url: config.issuer.appending(path: "protocol/openid-connect/auth"), resolvingAgainstBaseURL: false)
        components?.queryItems = [
            URLQueryItem(name: "response_type", value: "code"),
            URLQueryItem(name: "client_id", value: config.clientID),
            URLQueryItem(name: "redirect_uri", value: config.redirectURI.absoluteString),
            URLQueryItem(name: "scope", value: config.scopes.joined(separator: " ")),
            URLQueryItem(name: "code_challenge", value: challenge.challenge),
            URLQueryItem(name: "code_challenge_method", value: challenge.method),
        ]
        guard let url = components?.url else { throw OIDCAuthError.invalidConfiguration }
        return url
    }

    public func exchangeCode(config: OIDCConfiguration, code: String, verifier: String) async throws -> OIDCTokenResponse {
        _ = config
        _ = code
        _ = verifier
        // Lab stub: no network. Real exchange lands in #525.
        throw OIDCAuthError.exchangeFailed
    }
}

/// Test double that returns synthetic tokens without HTTP.
/// Lab double: returns deterministic tokens; pair with mock Hub in tests.
public struct LabOIDCAuthClient: OIDCAuthClient {
    public var accessToken: String
    public var operatorSubject: String

    public init(accessToken: String = "lab-access-token-opaque", operatorSubject: String = "operator_gear") {
        self.accessToken = accessToken
        self.operatorSubject = operatorSubject
    }

    public func makePKCEChallenge() -> PKCEChallenge {
        DefaultOIDCAuthClient().makePKCEChallenge()
    }

    public func beginAuthorization(config: OIDCConfiguration, challenge: PKCEChallenge) async throws -> URL {
        try await DefaultOIDCAuthClient().beginAuthorization(config: config, challenge: challenge)
    }

    public func exchangeCode(config: OIDCConfiguration, code: String, verifier: String) async throws -> OIDCTokenResponse {
        _ = config
        _ = code
        _ = verifier
        return OIDCTokenResponse(accessToken: accessToken, idToken: nil, expiresIn: 300, operatorSubject: operatorSubject)
    }
}

public typealias StubOIDCAuthClient = LabOIDCAuthClient

enum OIDCPKCE {
    static func randomURLSafeString(byteCount: Int) throws -> String {
        var bytes = [UInt8](repeating: 0, count: byteCount)
        let status = SecRandomCopyBytes(kSecRandomDefault, bytes.count, &bytes)
        guard status == errSecSuccess else { throw OIDCPendingStoreError.randomnessUnavailable }
        return Data(bytes).base64URLEncodedString()
    }

    static func s256Challenge(verifier: String) -> String {
        let digest = SHA256.hash(data: Data(verifier.utf8))
        return Data(digest).base64URLEncodedString()
    }
}

private extension Data {
    func base64URLEncodedString() -> String {
        base64EncodedString()
            .replacingOccurrences(of: "+", with: "-")
            .replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "=", with: "")
    }
}