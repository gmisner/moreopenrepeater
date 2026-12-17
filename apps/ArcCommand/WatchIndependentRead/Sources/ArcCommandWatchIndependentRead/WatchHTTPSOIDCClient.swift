import Foundation
import ArcCommandSDK

/// Foreground HTTPS token exchange for the Watch public client (lab mock + injectable transport).
public struct WatchHTTPSOIDCClient: OIDCAuthClient {
  private let http: ArcWatchHTTPTransport
  private let labAccessToken: String?
  private let labOperatorSubject: String?

  public init(
    http: ArcWatchHTTPTransport,
    labAccessToken: String? = nil,
    labOperatorSubject: String? = nil
  ) {
    self.http = http
    self.labAccessToken = labAccessToken
    self.labOperatorSubject = labOperatorSubject
  }

  public func makePKCEChallenge() -> PKCEChallenge {
    DefaultOIDCAuthClient().makePKCEChallenge()
  }

  public func beginAuthorization(config: OIDCConfiguration, challenge: PKCEChallenge) async throws -> URL {
    try await DefaultOIDCAuthClient().beginAuthorization(config: config, challenge: challenge)
  }

  public func exchangeCode(config: OIDCConfiguration, code: String, verifier: String) async throws -> OIDCTokenResponse {
    guard ArcCommandPolicy.clientAuthMethodAllowed(ClientAuthMethod.oidcAuthorizationCodePKCE.rawValue) else {
      throw OIDCAuthError.dashboardTokenNotPermitted
    }
    if let labAccessToken {
      return OIDCTokenResponse(
        accessToken: labAccessToken,
        idToken: nil,
        expiresIn: 300,
        operatorSubject: labOperatorSubject ?? "watch_operator_lab"
      )
    }
    let tokenURL = config.issuer.appending(path: "protocol/openid-connect/token")
    var components = URLComponents()
    components.queryItems = [
        URLQueryItem(name: "grant_type", value: "authorization_code"),
        URLQueryItem(name: "client_id", value: config.clientID),
        URLQueryItem(name: "code", value: code),
        URLQueryItem(name: "redirect_uri", value: config.redirectURI.absoluteString),
        URLQueryItem(name: "code_verifier", value: verifier),
    ]
    var request = URLRequest(url: tokenURL)
    request.httpMethod = "POST"
    request.setValue("application/x-www-form-urlencoded", forHTTPHeaderField: "Content-Type")
    request.httpBody = components.percentEncodedQuery?.data(using: .utf8)
    let response = try await http.data(for: request)
    guard (200 ..< 300).contains(response.statusCode) else {
      throw OIDCAuthError.exchangeFailed
    }
    struct TokenJSON: Decodable {
      var access_token: String
      var expires_in: TimeInterval
      var id_token: String?
    }
    let decoded = try JSONDecoder().decode(TokenJSON.self, from: response.body)
    return OIDCTokenResponse(
      accessToken: decoded.access_token,
      idToken: decoded.id_token,
      expiresIn: decoded.expires_in,
      operatorSubject: nil
    )
  }
}