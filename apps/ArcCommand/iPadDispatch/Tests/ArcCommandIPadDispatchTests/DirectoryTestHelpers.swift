import Foundation
@testable import ArcCommandSDK

let ipadDispatchTestNow = Date(timeIntervalSince1970: 1_735_708_800)

func ipadOnlineChannel(id: String, label: String = "Channel") -> ChannelRef {
    let site = id.split(separator: ".", maxSplits: 1).first.map(String.init) ?? id
    return ChannelRef(
        channelID: id,
        siteID: site,
        label: label,
        talkgroupID: 1,
        serviceClass: .amateur,
        pttAllowed: true,
        state: .online,
        lastSeenAt: ipadDispatchTestNow
    )
}

func ipadLabSnapshot(channels: [ChannelRef]) -> DirectorySnapshot {
    DirectorySnapshot(
        kind: DirectorySnapshot.kind,
        header: MessageHeader(
            schemaVersion: ArcCommandConstants.schemaVersion,
            messageID: "ipad_dispatch_test_dir_01",
            emittedAt: ipadDispatchTestNow,
            bootID: "boot000000000000000000000001",
            seq: 1,
            source: MessageSource(module: "test", version: "0")
        ),
        channels: channels,
        generatedAt: ipadDispatchTestNow,
        freshnessPolicy: ChannelFreshnessPolicy()
    )
}