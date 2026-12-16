import Foundation

public enum ArcWorkspaceStoreError: Error, Equatable {
    case profileMismatch
    case boundsExceeded
    case corruptData
    case unreadableSchema
}

public protocol ArcWorkspaceStore: Sendable {
    func loadCatalog(networkProfileID: String) throws -> ArcWorkspaceProfileCatalog
    func saveCatalog(_ catalog: ArcWorkspaceProfileCatalog) throws
    func deleteCatalog(networkProfileID: String) throws
}

/// File-backed lab store — one JSON file per network profile id (#534).
public final class FileArcWorkspaceStore: ArcWorkspaceStore, @unchecked Sendable {
    private let directoryURL: URL
    private let encoder: JSONEncoder
    private let decoder: JSONDecoder

    public init(directory: URL) {
        self.directoryURL = directory
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.sortedKeys]
        encoder.dateEncodingStrategy = .iso8601
        self.encoder = encoder
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        self.decoder = decoder
    }

    public func loadCatalog(networkProfileID: String) throws -> ArcWorkspaceProfileCatalog {
        let url = fileURL(for: networkProfileID)
        guard FileManager.default.fileExists(atPath: url.path) else {
            return ArcWorkspaceProfileCatalog(
                networkProfileID: networkProfileID,
                favoriteChannelIDs: [],
                namedWorkspaces: []
            )
        }
        let data = try Data(contentsOf: url)
        guard data.count <= ArcWorkspaceLimits.maxCatalogBytes else {
            throw ArcWorkspaceStoreError.boundsExceeded
        }
        let catalog: ArcWorkspaceProfileCatalog
        do {
            catalog = try ArcWorkspaceMigration.decodeCatalog(data: data, expectedProfileID: networkProfileID)
        } catch ArcWorkspaceStoreError.profileMismatch {
            throw ArcWorkspaceStoreError.profileMismatch
        } catch {
            return ArcWorkspaceProfileCatalog(
                networkProfileID: networkProfileID,
                favoriteChannelIDs: [],
                namedWorkspaces: []
            )
        }
        guard catalog.networkProfileID == networkProfileID else {
            throw ArcWorkspaceStoreError.profileMismatch
        }
        guard catalog.schemaVersion >= ArcWorkspaceSchema.minReadable else {
            throw ArcWorkspaceStoreError.unreadableSchema
        }
        return ArcWorkspacePolicy.migrate(catalog: catalog)
    }

    public func saveCatalog(_ catalog: ArcWorkspaceProfileCatalog) throws {
        let trimmed = ArcWorkspacePolicy.trimCatalog(ArcWorkspacePolicy.migrate(catalog: catalog))
        let data = try encoder.encode(trimmed)
        guard data.count <= ArcWorkspaceLimits.maxCatalogBytes else {
            throw ArcWorkspaceStoreError.boundsExceeded
        }
        try FileManager.default.createDirectory(at: directoryURL, withIntermediateDirectories: true)
        try data.write(to: fileURL(for: trimmed.networkProfileID), options: .atomic)
    }

    public func deleteCatalog(networkProfileID: String) throws {
        let url = fileURL(for: networkProfileID)
        if FileManager.default.fileExists(atPath: url.path) {
            try FileManager.default.removeItem(at: url)
        }
    }

    private func fileURL(for networkProfileID: String) -> URL {
        let safe = networkProfileID.replacingOccurrences(of: "/", with: "_")
        return directoryURL.appending(path: "workspace_\(safe).json")
    }
}

/// In-memory store for tests.
public final class InMemoryArcWorkspaceStore: ArcWorkspaceStore, @unchecked Sendable {
    private var catalogs: [String: ArcWorkspaceProfileCatalog] = [:]
    private let lock = NSLock()

    public init() {}

    public func loadCatalog(networkProfileID: String) throws -> ArcWorkspaceProfileCatalog {
        lock.lock()
        defer { lock.unlock() }
        return catalogs[networkProfileID]
            ?? ArcWorkspaceProfileCatalog(networkProfileID: networkProfileID, favoriteChannelIDs: [], namedWorkspaces: [])
    }

    public func saveCatalog(_ catalog: ArcWorkspaceProfileCatalog) throws {
        lock.lock()
        defer { lock.unlock() }
        catalogs[catalog.networkProfileID] = catalog
    }

    public func deleteCatalog(networkProfileID: String) throws {
        lock.lock()
        defer { lock.unlock() }
        catalogs.removeValue(forKey: networkProfileID)
    }
}