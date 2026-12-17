import Foundation

extension ArcWorkspaceChannelContext {
    /// Build restore context from the **effective authorized directory** in `directory`
    /// (post–`directory.subscribe` Hub filter). Does not read JWT `mor_arc.channels` (ADR 0019).
    @MainActor
    public static func from(directory: ArcDirectoryStore) -> ArcWorkspaceChannelContext {
        let visibleChannelIDs = Set(directory.channels.keys)
        let transmitAuthorized = Set(
            directory.channels.values.filter(\.pttAllowed).map(\.channelID)
        )
        return ArcWorkspaceChannelContext(
            knownChannelIDs: visibleChannelIDs,
            transmitAuthorizedChannelIDs: transmitAuthorized
        )
    }
}