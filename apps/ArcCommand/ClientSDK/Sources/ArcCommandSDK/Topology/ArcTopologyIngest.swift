import Foundation

public enum ArcTopologyIngest {
    @MainActor
    public static func ingest(
        _ message: ArcCommandMessage,
        controller: ArcTopologyController,
        now: Date
    ) {
        switch message {
        case .sitePresenceBatch(let batch):
            controller.applySitePresence(batch)
        case .directorySnapshot:
            controller.syncDirectoryReadScopeIfNeeded()
            controller.refresh(now: now)
        default:
            break
        }
    }
}