import Foundation
import ArcCommandSDK

/// Nonsensitive Watch read profile (ADR 0019 / ADR 0020). Separate public OIDC client from the handset.
public struct WatchReadNetworkProfile: Sendable, Codable, Hashable, Identifiable {
    public static let schemaVersion = 1
    public static let labWatchRedirectURI = URL(string: "com.mor.arccommand.watch:/oauth")!

    public var schemaVersionField: Int
    public var id: String
    public var name: String
    public var hubBaseURL: URL
    public var expectedHubID: String
    public var oidcIssuer: URL
    public var resourceAudience: String
    /// Distinct from handset `public_client_id` — required for credential isolation.
    public var watchPublicClientID: String
    public var networkLabel: String?

    public init(
        id: String,
        name: String,
        hubBaseURL: URL,
        expectedHubID: String,
        oidcIssuer: URL,
        resourceAudience: String,
        watchPublicClientID: String,
        networkLabel: String? = nil
    ) {
        self.schemaVersionField = Self.schemaVersion
        self.id = id
        self.name = name
        self.hubBaseURL = hubBaseURL
        self.expectedHubID = expectedHubID
        self.oidcIssuer = oidcIssuer
        self.resourceAudience = resourceAudience
        self.watchPublicClientID = watchPublicClientID
        self.networkLabel = networkLabel
    }

    enum CodingKeys: String, CodingKey {
        case schemaVersionField = "schema_version"
        case id, name
        case hubBaseURL = "hub_base_url"
        case expectedHubID = "expected_hub_id"
        case oidcIssuer = "oidc_issuer"
        case resourceAudience = "resource_audience"
        case watchPublicClientID = "watch_public_client_id"
        case networkLabel = "network_label"
    }

    public func watchOIDCConfiguration(
        redirectURI: URL = Self.labWatchRedirectURI,
        scopes: [String] = ["openid", "profile"]
    ) -> OIDCConfiguration {
        OIDCConfiguration(
            issuer: oidcIssuer,
            clientID: watchPublicClientID,
            redirectURI: redirectURI,
            scopes: scopes
        )
    }

    public func trustTupleMatches(discovery: WatchHubDiscoveryDocument, redirectIssuer: URL) -> Bool {
        discovery.hubID == expectedHubID
            && discovery.oidcIssuer == oidcIssuer
            && redirectIssuer == oidcIssuer
    }
}