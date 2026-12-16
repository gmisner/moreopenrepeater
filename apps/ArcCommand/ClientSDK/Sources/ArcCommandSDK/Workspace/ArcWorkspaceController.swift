import Foundation
import Observation

/// Per-profile favorites + named workspace persistence (#534). Never sets TX destination on restore.
@Observable
@MainActor
public final class ArcWorkspaceController {
    public let networkProfileID: String
    public private(set) var favoriteChannelIDs: Set<String> = []
    public private(set) var namedWorkspaces: [ArcNamedWorkspace] = []
    public private(set) var lastRestore: ArcWorkspaceRestoreResult?

    private let store: ArcWorkspaceStore

    public init(networkProfileID: String, store: ArcWorkspaceStore) {
        self.networkProfileID = networkProfileID
        self.store = store
    }

    public func reloadFromDisk() throws {
        let catalog = try store.loadCatalog(networkProfileID: networkProfileID)
        guard catalog.networkProfileID == networkProfileID else {
            throw ArcWorkspaceStoreError.profileMismatch
        }
        favoriteChannelIDs = Set(catalog.favoriteChannelIDs)
        namedWorkspaces = catalog.namedWorkspaces
    }

    public func isFavorite(_ channelID: String) -> Bool {
        favoriteChannelIDs.contains(channelID)
    }

    @discardableResult
    public func toggleFavorite(_ channelID: String) throws -> Bool {
        if favoriteChannelIDs.contains(channelID) {
            favoriteChannelIDs.remove(channelID)
        } else {
            guard favoriteChannelIDs.count < ArcWorkspaceLimits.maxFavoritesPerProfile else {
                throw ArcWorkspaceStoreError.boundsExceeded
            }
            favoriteChannelIDs.insert(channelID)
        }
        try persistFavoritesOnly()
        return favoriteChannelIDs.contains(channelID)
    }

    public func captureNamedWorkspace(
        name: String,
        session: ArcMonitorSession,
        layout: ArcWorkspaceDashboardLayout,
        rememberedTransmitChannelID: String?
    ) throws -> ArcNamedWorkspace {
        let snapshot = ArcWorkspacePolicy.captureSnapshot(
            networkProfileID: networkProfileID,
            favorites: favoriteChannelIDs,
            session: session,
            layout: layout,
            rememberedTransmitChannelID: rememberedTransmitChannelID
        )
        let workspace = ArcNamedWorkspace(
            id: UUID().uuidString,
            name: name,
            updatedAt: Date(),
            snapshot: snapshot
        )
        var catalog = try store.loadCatalog(networkProfileID: networkProfileID)
        try ArcWorkspacePolicy.upsertNamedWorkspace(&catalog, workspace: workspace)
        catalog.favoriteChannelIDs = favoriteChannelIDs.sorted()
        try store.saveCatalog(catalog)
        namedWorkspaces = catalog.namedWorkspaces
        return workspace
    }

    public func restoreNamedWorkspace(
        id: String,
        context: ArcWorkspaceChannelContext,
        directory: ArcDirectoryStore,
        monitor: ArcMonitorController,
        now: Date
    ) async throws -> ArcWorkspaceRestoreResult {
        let catalog = try store.loadCatalog(networkProfileID: networkProfileID)
        guard let workspace = catalog.namedWorkspaces.first(where: { $0.id == id }) else {
            throw ArcWorkspaceStoreError.corruptData
        }
        return try await applyRestoredSnapshot(
            workspace.snapshot,
            context: context,
            directory: directory,
            monitor: monitor,
            now: now
        )
    }

    public func applyRestoredSnapshot(
        _ snapshot: ArcWorkspaceSnapshot,
        context: ArcWorkspaceChannelContext,
        directory: ArcDirectoryStore,
        monitor: ArcMonitorController,
        now: Date
    ) async throws -> ArcWorkspaceRestoreResult {
        guard snapshot.networkProfileID == networkProfileID else {
            throw ArcWorkspaceStoreError.profileMismatch
        }
        let transmitBefore = directory.transmitChannelID
        let result = ArcWorkspacePolicy.restoreSnapshot(snapshot, context: context, now: now, directory: directory)
        favoriteChannelIDs = Set(result.appliedSnapshot.favoriteChannelIDs)
        var session = monitor.session
        ArcWorkspacePolicy.applyRestoredMonitorState(
            result.appliedSnapshot,
            to: &session,
            capabilities: session.capabilities
        )
        directory.setMonitorChannelIDs(Set(result.appliedSnapshot.manualMonitorChannelIDs))
        assert(directory.transmitChannelID == nil, "restore must clear TX destination")
        _ = transmitBefore
        await monitor.applyWorkspaceMonitorSession(session)
        lastRestore = result
        try persistFavoritesOnly()
        return result
    }

    private func persistFavoritesOnly() throws {
        var catalog = try store.loadCatalog(networkProfileID: networkProfileID)
        catalog.favoriteChannelIDs = favoriteChannelIDs.sorted()
        try store.saveCatalog(catalog)
        namedWorkspaces = catalog.namedWorkspaces
    }
}