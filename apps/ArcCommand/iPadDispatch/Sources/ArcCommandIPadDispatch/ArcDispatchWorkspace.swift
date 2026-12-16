import ArcCommandSDK
import Foundation

extension ArcDispatchLayoutConfiguration {
    func workspaceLayout() -> ArcWorkspaceDashboardLayout {
        ArcWorkspaceDashboardLayout(
            sidebarWidth: sidebarWidth,
            channelColumnMinimumWidth: channelColumnMinimumWidth,
            showsActivityTimeline: showsActivityTimeline,
            txPanelPinned: txPanelPinned
        )
    }

    mutating func applyWorkspaceLayout(_ payload: ArcWorkspaceDashboardLayout) {
        if let sidebarWidth = payload.sidebarWidth { self.sidebarWidth = sidebarWidth }
        if let channelColumnMinimumWidth = payload.channelColumnMinimumWidth {
            self.channelColumnMinimumWidth = channelColumnMinimumWidth
        }
        if let showsActivityTimeline = payload.showsActivityTimeline {
            self.showsActivityTimeline = showsActivityTimeline
        }
        if let txPanelPinned = payload.txPanelPinned { self.txPanelPinned = txPanelPinned }
    }
}

extension ArcDispatchConsoleModel {
    public func attachWorkspace(profileID: String, store: ArcWorkspaceStore = InMemoryArcWorkspaceStore()) {
        workspaceController = ArcWorkspaceController(networkProfileID: profileID, store: store)
        try? workspaceController?.reloadFromDisk()
    }

    public func isFavorite(_ channelID: String) -> Bool {
        workspaceController?.isFavorite(channelID) ?? false
    }

    public func toggleFavorite(_ channelID: String) throws {
        _ = try workspaceController?.toggleFavorite(channelID)
    }

    public func saveWorkspace(named name: String) throws {
        guard let workspaceController else { return }
        _ = try workspaceController.captureNamedWorkspace(
            name: name,
            session: monitorController.session,
            layout: layout.workspaceLayout(),
            rememberedTransmitChannelID: directoryStore.transmitChannelID
        )
    }

    @discardableResult
    public func restoreWorkspace(named name: String, now: Date) async throws -> ArcWorkspaceRestoreResult {
        guard let workspaceController else {
            throw ArcWorkspaceStoreError.corruptData
        }
        guard let workspace = workspaceController.namedWorkspaces.first(where: { $0.name == name }) else {
            throw ArcWorkspaceStoreError.corruptData
        }
        let result = try await workspaceController.restoreNamedWorkspace(
            id: workspace.id,
            context: ArcWorkspaceChannelContext.from(directory: directoryStore),
            directory: directoryStore,
            monitor: monitorController,
            now: now
        )
        layout.applyWorkspaceLayout(result.appliedSnapshot.layout)
        transmitRestoreHint = result.transmitHintChannelID.flatMap { directoryStore.channels[$0]?.label }
        return result
    }
}