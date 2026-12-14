import Foundation

/// Nonsensitive network profile (ADR 0019). Credentials are never stored here.
public struct NetworkProfile: Sendable, Codable, Hashable, Identifiable {
    public static let schemaVersion = 1

    public var schemaVersionField: Int
    public var id: String
    public var name: String
    public var hubBaseURL: URL
    public var expectedHubID: String
    public var oidcIssuer: URL
    public var resourceAudience: String
    public var publicClientID: String
    public var networkLabel: String?

    public init(
        id: String,
        name: String,
        hubBaseURL: URL,
        expectedHubID: String,
        oidcIssuer: URL,
        resourceAudience: String,
        publicClientID: String,
        networkLabel: String? = nil
    ) {
        self.schemaVersionField = Self.schemaVersion
        self.id = id
        self.name = name
        self.hubBaseURL = hubBaseURL
        self.expectedHubID = expectedHubID
        self.oidcIssuer = oidcIssuer
        self.resourceAudience = resourceAudience
        self.publicClientID = publicClientID
        self.networkLabel = networkLabel
    }

    enum CodingKeys: String, CodingKey {
        case schemaVersionField = "schema_version"
        case id, name
        case hubBaseURL = "hub_base_url"
        case expectedHubID = "expected_hub_id"
        case oidcIssuer = "oidc_issuer"
        case resourceAudience = "resource_audience"
        case publicClientID = "public_client_id"
        case networkLabel = "network_label"
    }

    public func oidcConfiguration(redirectURI: URL, scopes: [String] = ["openid", "profile"]) -> OIDCConfiguration {
        OIDCConfiguration(issuer: oidcIssuer, clientID: publicClientID, redirectURI: redirectURI, scopes: scopes)
    }

    public func trustTupleMatches(discovery: HubDiscoveryDocument, redirectIssuer: URL) -> Bool {
        discovery.hubID == expectedHubID
            && discovery.oidcIssuer == oidcIssuer
            && redirectIssuer == oidcIssuer
    }
}