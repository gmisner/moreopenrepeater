import Foundation

/// Maps existing hub messages into the history store (no new wire kinds).
public enum ArcTransmissionHistoryIngest {
    public static func preferredChannelID(forSite siteID: String, channels: [String: ChannelRef]) -> String? {
        let siteChannels = channels.values.filter { $0.siteID == siteID }
        if let main = siteChannels.first(where: { $0.channelID.hasSuffix(".main") }) {
            return main.channelID
        }
        return siteChannels.sorted(by: { $0.label < $1.label }).first?.channelID
    }

    @MainActor
    public static func ingest(
        _ message: ArcCommandMessage,
        store: ArcTransmissionHistoryStore,
        directory: ArcDirectoryStore,
        transmitChannelID: String?,
        now: Date
    ) {
        switch message {
        case .sitePresenceBatch(let batch):
            store.ingestSitePresence(
                batch,
                channelResolver: { siteID in
                    preferredChannelID(forSite: siteID, channels: directory.channels)
                },
                channelLabel: { id in directory.channels[id]?.label },
                now: now
            )
        case .txDecision(let decision):
            let channelID = transmitChannelID ?? directory.transmitChannelID
            store.ingestTxDecision(
                decision,
                channelID: channelID,
                channelLabel: channelID.flatMap { directory.channels[$0]?.label },
                now: now
            )
        default:
            break
        }
    }

    @MainActor
    public static func ingestTxRequest(
        _ request: TxRequest,
        store: ArcTransmissionHistoryStore,
        directory: ArcDirectoryStore,
        now: Date
    ) {
        store.ingestTxRequest(
            request,
            channelLabel: directory.channels[request.channelID]?.label,
            now: now
        )
    }
}