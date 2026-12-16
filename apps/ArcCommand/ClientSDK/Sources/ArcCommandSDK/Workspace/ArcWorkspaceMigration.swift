import Foundation

enum ArcWorkspaceMigration {
    /// Legacy schema v1 catalogs (pre–named-workspace list) still load through the current model.
    static func decodeCatalog(data: Data, expectedProfileID: String) throws -> ArcWorkspaceProfileCatalog {
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        if let catalog = try? decoder.decode(ArcWorkspaceProfileCatalog.self, from: data) {
            return ArcWorkspacePolicy.migrate(catalog: catalog)
        }

        struct LegacyV1: Decodable {
            var schemaVersion: Int?
            var networkProfileID: String?
            var favoriteChannelIDs: [String]?

            enum CodingKeys: String, CodingKey {
                case schemaVersion = "schema_version"
                case networkProfileID = "network_profile_id"
                case favoriteChannelIDs = "favorite_channel_ids"
            }
        }
        let legacy = try decoder.decode(LegacyV1.self, from: data)
        let profileID = legacy.networkProfileID ?? expectedProfileID
        guard profileID == expectedProfileID else {
            throw ArcWorkspaceStoreError.profileMismatch
        }
        return ArcWorkspacePolicy.migrate(
            catalog: ArcWorkspaceProfileCatalog(
                networkProfileID: profileID,
                favoriteChannelIDs: legacy.favoriteChannelIDs ?? [],
                namedWorkspaces: []
            )
        )
    }
}