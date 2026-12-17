import Foundation

public enum ArcWorkspaceStoreFactory: Sendable {
    /// App-container Application Support: `…/Application Support/ArcCommand/Workspaces/` (#561).
    /// One `workspace_<profile-id>.json` per network profile (see `FileArcWorkspaceStore`).
    public static func applicationSupportWorkspacesDirectory(
        fileManager: FileManager = .default
    ) throws -> URL {
        guard let base = fileManager.urls(for: .applicationSupportDirectory, in: .userDomainMask).first else {
            throw ArcWorkspaceStoreError.corruptData
        }
        return base.appending(path: "ArcCommand/Workspaces", directoryHint: .isDirectory)
    }

    public static func makeFileStoreInApplicationSupport(
        fileManager: FileManager = .default
    ) throws -> FileArcWorkspaceStore {
        FileArcWorkspaceStore(directory: try applicationSupportWorkspacesDirectory(fileManager: fileManager))
    }
}