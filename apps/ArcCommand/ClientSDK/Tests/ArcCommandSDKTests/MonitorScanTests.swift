import Foundation
import Testing
@testable import ArcCommandSDK

@Test func hubCapabilitiesParseMixStereoAndLimit() {
    let caps = ArcHubMonitorCapabilities.parse([
        "directory.v1",
        "multi.monitor",
        "multi.monitor.mix",
        "multi.monitor.stereo",
        "multi.monitor.limit.2",
    ])
    #expect(caps.multiMonitor)
    #expect(caps.mixedMultiStream)
    #expect(caps.splitStereo)
    #expect(caps.maxConcurrentAudioChannels == 2)
}

@Test func overlappingSpeakersPreferPriorityTier() {
    let acts = [
        MonitorSpeakerActivity(channelID: "b", speakerRef: "s1", startedAtMonotonic: 1),
        MonitorSpeakerActivity(channelID: "a", speakerRef: "s2", startedAtMonotonic: 2),
    ]
    let winner = ArcMonitorPolicy.resolveOverlappingSpeakers(
        activities: acts,
        priorityChannelIDs: ["a"],
        scanOrder: ["b", "a"]
    )
    #expect(winner == "a")
}

@Test func overlappingSpeakersUseScanOrderWhenNoPriority() {
    let acts = [
        MonitorSpeakerActivity(channelID: "z", speakerRef: "s1", startedAtMonotonic: 1),
        MonitorSpeakerActivity(channelID: "y", speakerRef: "s2", startedAtMonotonic: 0),
    ]
    let winner = ArcMonitorPolicy.resolveOverlappingSpeakers(
        activities: acts,
        priorityChannelIDs: [],
        scanOrder: ["y", "z"]
    )
    #expect(winner == "y")
}

@Test func resourceLimitRefusesBeyondMax() {
    let caps = ArcHubMonitorCapabilities(multiMonitor: true, mixedMultiStream: true, maxConcurrentAudioChannels: 2)
    let known: Set<String> = ["a", "b", "c"]
    var admitted: Set<String> = ["a", "b"]
    let event = ArcMonitorPolicy.admitMonitorChannel(
        channelID: "c",
        currentMonitorIDs: admitted,
        knownChannelIDs: known,
        capabilities: caps
    )
    #expect(!event.admitted)
    #expect(event.reason == .concurrentLimit)
    _ = admitted.insert("c")
}

@Test func singleStreamCapabilityRefusesSecondMonitor() {
    let caps = ArcHubMonitorCapabilities(multiMonitor: true, mixedMultiStream: false, maxConcurrentAudioChannels: 4)
    let event = ArcMonitorPolicy.admitMonitorChannel(
        channelID: "b",
        currentMonitorIDs: ["a"],
        knownChannelIDs: ["a", "b"],
        capabilities: caps
    )
    #expect(!event.admitted)
    #expect(event.reason == .singleStreamOnly)
}

@Test func priorityScanFocusesPriorityActivity() {
    let plan = ScanPlan(channelOrder: ["low", "high", "mid"], dwellSeconds: 5, hangSeconds: 2)
    let focus = ArcMonitorPolicy.priorityScanFocusChannel(
        plan: plan,
        priorityChannelIDs: ["high"],
        activeSpeakers: [
            MonitorSpeakerActivity(channelID: "low", speakerRef: "x", startedAtMonotonic: 1),
            MonitorSpeakerActivity(channelID: "high", speakerRef: "y", startedAtMonotonic: 2),
        ],
        scanIndex: 0,
        nowMonotonic: 10,
        lastAdvanceMonotonic: 0,
        hangUntilMonotonic: nil
    )
    #expect(focus.focus == "high")
}

@Test @MainActor func transmitDestinationInvariantInMonitorController() async {
    let directory = ArcDirectoryStore()
    let now = Date()
    directory.applySnapshot(
        DirectorySnapshot(
            kind: DirectorySnapshot.kind,
            header: MessageHeader(
                schemaVersion: 1,
                messageID: "m",
                emittedAt: now,
                bootID: "b",
                seq: 1,
                source: MessageSource(module: "t", version: "0")
            ),
            channels: [
                ChannelRef(
                    channelID: "a",
                    siteID: "site_1",
                    label: "A",
                    talkgroupID: 1,
                    serviceClass: .amateur,
                    pttAllowed: true,
                    state: .online,
                    lastSeenAt: now
                ),
                ChannelRef(
                    channelID: "b",
                    siteID: "site_1",
                    label: "B",
                    talkgroupID: 2,
                    serviceClass: .amateur,
                    pttAllowed: true,
                    state: .online,
                    lastSeenAt: now
                ),
            ],
            generatedAt: now,
            freshnessPolicy: ChannelFreshnessPolicy()
        ),
        now: now
    )
    _ = directory.setTransmitDestination("a", now: now)
    let controller = ArcMonitorController()
    controller.bind(directoryStore: directory, coordinator: nil)
    await controller.setMode(.traditionalScan(ScanPlan(channelOrder: ["a", "b"])))
    await controller.tickScan(nowMonotonic: 100)
    #expect(directory.transmitChannelID == "a")
    await controller.setScanPaused(true)
    await controller.toggleMonitor("b")
    #expect(directory.transmitChannelID == "a")
}

@Test func mixedLayoutDegradesWithoutMixCapability() {
    let caps = ArcHubMonitorCapabilities(multiMonitor: true, mixedMultiStream: false, maxConcurrentAudioChannels: 4)
    let layout = ArcMonitorPolicy.effectiveAudioLayout(
        mode: .idle,
        capabilities: caps,
        monitorIDs: ["a", "b"],
        activeSpeakers: [
            MonitorSpeakerActivity(channelID: "a", speakerRef: "1", startedAtMonotonic: 1),
            MonitorSpeakerActivity(channelID: "b", speakerRef: "2", startedAtMonotonic: 2),
        ],
        priorityChannelIDs: [],
        scanOrder: ["a", "b"]
    )
  if case .single(let id) = layout {
        #expect(id == "a")
    } else {
        Issue.record("expected single-stream degradation")
    }
}

@Test func stereoLayoutWhenCapable() {
    let caps = ArcHubMonitorCapabilities(
        multiMonitor: true,
        mixedMultiStream: true,
        splitStereo: true,
        maxConcurrentAudioChannels: 2
    )
    let layout = ArcMonitorPolicy.effectiveAudioLayout(
        mode: .idle,
        capabilities: caps,
        monitorIDs: ["chan_b", "chan_a"],
        activeSpeakers: [],
        priorityChannelIDs: [],
        scanOrder: []
    )
  if case .stereo(let left, let right) = layout {
        #expect(left == "chan_a")
        #expect(right == "chan_b")
    } else {
        Issue.record("expected stereo layout")
    }
}

@Test func visualOnlyModeHasSilentAudioLayout() {
    let caps = ArcHubMonitorCapabilities.labDefault
    let layout = ArcMonitorPolicy.effectiveAudioLayout(
        mode: .visualOnly(["a", "b"]),
        capabilities: caps,
        monitorIDs: ["a", "b"],
        activeSpeakers: [MonitorSpeakerActivity(channelID: "a", speakerRef: "x", startedAtMonotonic: 0)],
        priorityChannelIDs: [],
        scanOrder: []
    )
    #expect(layout == .silent)
}