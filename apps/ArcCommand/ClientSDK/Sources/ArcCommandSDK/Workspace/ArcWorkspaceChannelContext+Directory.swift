import Foundation

extension ArcWorkspaceChannelContext {
    @MainActor
    public static func from(
        directory: ArcDirectoryStore,
        transmitAuthorizedChannelIDs: Set<String>? = nil
    ) -> ArcWorkspaceChannelContext {
        ArcWorkspaceChannelContext(
            knownChannelIDs: Set(directory.channels.keys),
            transmitAuthorizedChannelIDs: transmitAuthorizedChannelIDs
        )
    }
}