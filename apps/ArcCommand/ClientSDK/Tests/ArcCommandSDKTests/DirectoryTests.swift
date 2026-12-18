import Foundation
import Testing
@testable import ArcCommandSDK

private let contractNow = ArcCommandDates.parse("2026-12-14T20:01:00Z")!

@Test @MainActor func directoryStoreSeparatesMonitorAndTransmit() async {
    let store = ArcDirectoryStore()
    let snap = labSnapshot(channels: [
        onlineChannel(id: "site_27175.main"),
        onlineChannel(id: "site_27175.ip", label: "W7DAM IP bridge"),
    ])
    await store.applySnapshot(snap, now: contractNow)
    await store.setMonitorChannelIDs(["site_27175.main", "site_27175.ip"])
  #expect(await store.setTransmitDestination("site_27175.main", now: contractNow) == nil)
    #expect(store.transmitChannelID == "site_27175.main")
    #expect(store.monitorChannelIDs.count == 2)
}

@Test func missingFrequencyLabelHasNoFrequencySummary() {
    let label = "N7ABC GMRS TG 312"
    #expect(ArcDirectoryPolicy.frequencySummary(fromLabel: label) == nil)
    #expect(!ArcDirectoryPolicy.isIPOnlyEndpoint(label: label, frequencySummary: nil))
}

@Test func ipOnlyEndpointDetected() {
    let label = "W7DAM IP bridge"
    #expect(ArcDirectoryPolicy.frequencySummary(fromLabel: label) == nil)
    #expect(ArcDirectoryPolicy.isIPOnlyEndpoint(label: label, frequencySummary: nil))
}

@Test @MainActor func snapshotUpdateRevokesMissingChannels() async {
    let store = ArcDirectoryStore()
    let first = labSnapshot(channels: [onlineChannel(id: "site_27175.main")])
    await store.applySnapshot(first, now: contractNow)
    _ = await store.setTransmitDestination("site_27175.main", now: contractNow)
    let second = labSnapshot(channels: [])
    await store.applySnapshot(second, now: contractNow)
    #expect(store.lastRemovedChannelIDs.contains("site_27175.main"))
    #expect(store.transmitChannelID == nil)
}

@Test @MainActor func staleChannelDeniedForTransmit() async {
    let store = ArcDirectoryStore()
    var stale = onlineChannel(id: "site_27175.main")
    stale.state = .stale
    stale.lastSeenAt = contractNow.addingTimeInterval(-6)
    await store.applySnapshot(labSnapshot(channels: [stale]), now: contractNow)
    #expect(await store.setTransmitDestination("site_27175.main", now: contractNow) == .destinationStale)
    await store.setMonitorChannelIDs(["site_27175.main"])
    #expect(store.monitorChannelIDs.contains("site_27175.main"))
}

@Test @MainActor func mockHubDirectoryScopeAndStaleTx() async throws {
    let welcomeData = try loadFixture("arc_command_hub_welcome.json")
    guard case .hubWelcome(let template) = try ArcCommandMessageCodec.parse(data: welcomeData) else { return }

    let hub = MockArcCommandHub(
        welcomeTemplate: template,
        initialChannelStates: [
            "site_27175.main": .online,
            "site_1999.main": .stale,
        ],
        sessionGrantScopes: [.monitor, .directoryRead, .pttRequest],
        allowedSites: ["site_27175"]
    )
    let clientTransport = InMemorySignalingTransport(link: hub.link, role: .client)
    let discovery = StaticDiscoveryClient(
        document: HubDiscoveryDocument(
            hubID: template.hubID,
            signalingURL: URL(string: "wss://hub.example-club/signaling")!,
            oidcIssuer: URL(string: "https://auth.example-club/realms/mor")!
        )
    )
    let store = ArcSessionStateStore()
    let directoryStore = ArcDirectoryStore()
    let config = ArcSessionConfiguration(
        hubBaseURL: URL(string: "https://hub.example-club")!,
        selectedHubID: template.hubID,
        clientInstallID: "d4e5f60718293a4b5c6d7e8f901234ab",
        sessionBootID: "sessboot0000000000000000000001",
        oidc: OIDCConfiguration(
            issuer: URL(string: "https://auth.example-club/realms/mor")!,
            clientID: "arc-command-ios",
            redirectURI: URL(string: "com.mor.arccommand:/oauth")!
        )
    )
    let coordinator = ArcSessionCoordinator(
        configuration: config,
        store: store,
        directoryStore: directoryStore,
        discovery: discovery,
        signaling: clientTransport,
        now: { contractNow }
    )

    async let connectResult: Void = coordinator.connect()
    for _ in 0..<80 {
        _ = try await hub.runOnce(now: contractNow)
        if store.snapshot.sessionLeaseToken != nil { break }
        try await Task.sleep(for: .milliseconds(5))
    }
    try await connectResult
    for _ in 0..<40 {
        _ = try await hub.runOnce(now: contractNow)
        do {
            try await coordinator.ingestInbound()
        } catch ArcSessionError.transportTimeout {
            continue
        }
        if !directoryStore.channels.isEmpty { break }
    }

    #expect(!directoryStore.channels.keys.contains("site_1999.main"))
    #expect(directoryStore.channels["site_27175.main"] != nil)
    #expect(directoryStore.channels["site_27175.ip"] != nil)

    try await coordinator.updateMonitorSelection(["site_27175.ip"])
    _ = await coordinator.setTransmitDestination("site_27175.main")
    #expect(directoryStore.monitorChannelIDs == ["site_27175.ip"])
    #expect(directoryStore.transmitChannelID == "site_27175.main")
    #expect(directoryStore.canTransmit(to: "site_27175.main", now: contractNow))

    hub.setChannelState("site_27175.main", .offline)
    try await coordinator.subscribeDirectory()
    for _ in 0..<8 {
        _ = try await hub.runOnce(now: contractNow)
        do {
            try await coordinator.ingestInbound()
        } catch ArcSessionError.transportTimeout {
            continue
        }
        if directoryStore.channels["site_27175.main"]?.state == .offline { break }
    }
    #expect(directoryStore.channels["site_27175.main"]?.state == .offline)
    #expect(!directoryStore.canTransmit(to: "site_27175.main", now: contractNow))
    do {
        try await coordinator.requestPTT(
            channelID: "site_27175.main",
            idempotencyKey: "ptt-dir-offline",
            wireNonce: "nonce_dir_offline_1"
        )
        Issue.record("offline TX should be rejected client-side")
    } catch ArcSessionError.directoryTransmitDenied(let failure) {
        #expect(failure == .destinationOffline)
    }
}

private func onlineChannel(id: String, label: String = "W7DAM 447.725 MHz FM") -> ChannelRef {
    let site = id.split(separator: ".", maxSplits: 1).first.map(String.init) ?? id
    return ChannelRef(
        channelID: id,
        siteID: site,
        label: label,
        talkgroupID: 1,
        serviceClass: .amateur,
        pttAllowed: true,
        state: .online,
        lastSeenAt: contractNow
    )
}

private func labSnapshot(channels: [ChannelRef]) -> DirectorySnapshot {
    DirectorySnapshot(
        kind: DirectorySnapshot.kind,
        header: MessageHeader(
            schemaVersion: ArcCommandConstants.schemaVersion,
            messageID: "dirtest00000000000000000001",
            emittedAt: contractNow,
            bootID: "boot000000000000000000000001",
            seq: 1,
            source: MessageSource(module: "test", version: "0")
        ),
        channels: channels,
        generatedAt: contractNow,
        freshnessPolicy: ChannelFreshnessPolicy()
    )
}

private func loadFixture(_ name: String) throws -> Data {
    let base = name.replacingOccurrences(of: ".json", with: "")
    guard let url = Bundle.module.url(forResource: base, withExtension: "json", subdirectory: "Fixtures") else {
        throw NSError(domain: "ArcCommandSDKTests", code: 1)
    }
    return try Data(contentsOf: url)
}