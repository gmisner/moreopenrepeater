import Foundation
import Testing
@testable import ArcCommandSDK

private let topoNow = ArcCommandDates.parse("2026-12-16T16:00:00Z")!

@Test @MainActor func topologyMissingCoordinatesOmitsMapAnnotations() {
    let directory = ArcDirectoryStore()
    let controller = ArcTopologyController()
    controller.bind(directoryStore: directory)
    directory.applySnapshot(
        DirectorySnapshot(
            kind: DirectorySnapshot.kind,
            header: sampleHeader(id: "dir1"),
            channels: [
                ChannelRef(
                    channelID: "site_1999.main",
                    siteID: "site_1999",
                    label: "N7ABC GMRS TG 312",
                    talkgroupID: 312,
                    serviceClass: .gmrs,
                    pttAllowed: true,
                    state: .online,
                    lastSeenAt: topoNow
                ),
            ],
            generatedAt: topoNow,
            freshnessPolicy: ChannelFreshnessPolicy()
        ),
        now: topoNow
    )
    controller.applyHubTelemetry(
        ArcHubTopologyTelemetry(peerLinks: [], publishedCoordinates: [], generatedAt: topoNow)
    )
    #expect(controller.snapshot.mapAnnotations.isEmpty)
    #expect(controller.snapshot.rows.contains(where: { $0.kind == .site }))
}

@Test @MainActor func topologyPublishedCoordinatesOnlyNoSpeakerInference() {
    let directory = ArcDirectoryStore()
    let controller = ArcTopologyController()
    controller.bind(directoryStore: directory)
    directory.applySnapshot(labDirectorySnapshot(now: topoNow), now: topoNow)
    let speaker = SpeakerIdentity(
        speakerRef: "speaker:remote:abc",
        callsign: "K7MOBILE",
        displayName: "Mobile op",
        sourceSiteID: "site_27175",
        sourceType: .remoteCommand,
        verification: SpeakerVerification(level: .unverified, verifiedAt: nil)
    )
    controller.applySitePresence(
        SitePresenceBatch(
            kind: SitePresenceBatch.kind,
            header: sampleHeader(id: "pres1"),
            rows: [
                SitePresenceRow(
                    siteID: "site_27175",
                    state: .online,
                    lastSeenAt: topoNow,
                    freshness: Freshness(observedAt: topoNow, maxAgeSeconds: 5),
                    activeSpeaker: speaker
                ),
            ]
        )
    )
    controller.applyHubTelemetry(MockTopologyCatalog.defaultTelemetry(siteIDs: ["site_27175", "site_1999"], now: topoNow))
  #expect(controller.snapshot.mapAnnotations.count == 2)
  #expect(!controller.snapshot.mapAnnotations.contains(where: { $0.title.contains("K7MOBILE") }))
}

@Test @MainActor func topologyPrivacyScopeFiltersSitesAndPeers() {
    let directory = ArcDirectoryStore()
    let controller = ArcTopologyController()
    controller.bind(directoryStore: directory, allowedSiteIDs: ["site_27175"])
    directory.applySnapshot(labDirectorySnapshot(now: topoNow), now: topoNow)
    controller.applyHubTelemetry(MockTopologyCatalog.defaultTelemetry(siteIDs: ["site_27175", "site_1999"], now: topoNow))
    let siteIDs = Set(controller.snapshot.rows.compactMap(\.siteID))
    #expect(siteIDs.contains("site_27175"))
    #expect(!siteIDs.contains("site_1999"))
    #expect(!controller.snapshot.rows.contains(where: { $0.kind == .peer }))
}

@Test @MainActor func topologyExplicitOfflineDespiteFreshLastSeen() {
    let directory = ArcDirectoryStore()
    let controller = ArcTopologyController()
    controller.now = { topoNow }
    controller.bind(directoryStore: directory)
    directory.applySnapshot(labDirectorySnapshot(now: topoNow), now: topoNow)
    controller.applySitePresence(
        SitePresenceBatch(
            kind: SitePresenceBatch.kind,
            header: sampleHeader(id: "pres-disc"),
            rows: [
                SitePresenceRow(
                    siteID: "site_27175",
                    state: .offline,
                    lastSeenAt: topoNow,
                    freshness: Freshness(observedAt: topoNow, maxAgeSeconds: 5),
                    activeSpeaker: nil
                ),
            ]
        )
    )
    let siteRow = controller.snapshot.rows.first(where: { $0.kind == .site && $0.siteID == "site_27175" })
    #expect(siteRow?.freshness.state == .offline)
    #expect(siteRow?.freshness.statusLabel == "Offline")
}

@Test @MainActor func topologyStaleOfflineTransitions() {
    let policy = ChannelFreshnessPolicy(staleAfterSeconds: 5, offlineAfterSeconds: 15)
    let directory = ArcDirectoryStore()
    let controller = ArcTopologyController()
    controller.now = { topoNow }
    controller.bind(directoryStore: directory)
    var snap = labDirectorySnapshot(now: topoNow)
    snap.freshnessPolicy = policy
    directory.applySnapshot(snap, now: topoNow)
    let staleAt = topoNow.addingTimeInterval(-6)
    controller.applySitePresence(
        SitePresenceBatch(
            kind: SitePresenceBatch.kind,
            header: sampleHeader(id: "pres-stale"),
            rows: [
                SitePresenceRow(
                    siteID: "site_27175",
                    state: .online,
                    lastSeenAt: staleAt,
                    freshness: Freshness(observedAt: staleAt, maxAgeSeconds: 5),
                    activeSpeaker: nil
                ),
            ]
        )
    )
    let siteRow = controller.snapshot.rows.first(where: { $0.kind == .site && $0.siteID == "site_27175" })
    #expect(siteRow?.freshness.state == .stale)
    #expect(siteRow?.freshness.statusLabel == "Stale")

    let offlineAt = topoNow.addingTimeInterval(-20)
    controller.applySitePresence(
        SitePresenceBatch(
            kind: SitePresenceBatch.kind,
            header: sampleHeader(id: "pres-off"),
            rows: [
                SitePresenceRow(
                    siteID: "site_27175",
                    state: .online,
                    lastSeenAt: offlineAt,
                    freshness: Freshness(observedAt: offlineAt, maxAgeSeconds: 5),
                    activeSpeaker: nil
                ),
            ]
        )
    )
    let offlineRow = controller.snapshot.rows.first(where: { $0.kind == .site && $0.siteID == "site_27175" })
    #expect(offlineRow?.freshness.state == .offline)
}

@Test @MainActor func topologyDirectoryChangeAddsAndRemovesSites() {
    let directory = ArcDirectoryStore()
    let controller = ArcTopologyController()
    controller.bind(directoryStore: directory)
    directory.applySnapshot(labDirectorySnapshot(now: topoNow), now: topoNow)
    controller.applyHubTelemetry(MockTopologyCatalog.defaultTelemetry(siteIDs: ["site_27175", "site_1999"], now: topoNow))
    #expect(controller.snapshot.rows.contains(where: { $0.siteID == "site_1999" }))

    directory.applySnapshot(
        DirectorySnapshot(
            kind: DirectorySnapshot.kind,
            header: sampleHeader(id: "dir-trim"),
            channels: MockDirectoryCatalog.defaultChannels(siteIDs: ["site_27175"], hubID: "hub_dispatch_1", now: topoNow),
            generatedAt: topoNow,
            freshnessPolicy: ChannelFreshnessPolicy()
        ),
        now: topoNow
    )
    controller.refresh(now: topoNow)
    #expect(!controller.snapshot.rows.contains(where: { $0.siteID == "site_1999" }))
}

@Test @MainActor func mockHubSitePresenceIngestUpdatesTopology() async throws {
    let welcomeData = try loadTopologyFixture("arc_command_hub_welcome.json")
    guard case .hubWelcome(let welcome) = try ArcCommandMessageCodec.parse(data: welcomeData) else {
        Issue.record("bad welcome fixture")
        return
    }
    let hub = MockArcCommandHub(welcomeTemplate: welcome)
    let clientTransport = InMemorySignalingTransport(link: hub.link, role: .client)
    let directory = ArcDirectoryStore()
    let controller = ArcTopologyController()
    controller.now = { topoNow }
    controller.bind(directoryStore: directory)
    directory.applySnapshot(labDirectorySnapshot(now: topoNow), now: topoNow)
    controller.applyHubTelemetry(hub.hubTopologyTelemetry(now: topoNow)!)

    try await hub.emitSitePresence(
        rows: [
            SitePresenceRow(
                siteID: "site_27175",
                state: .online,
                lastSeenAt: topoNow,
                freshness: Freshness(observedAt: topoNow, maxAgeSeconds: 5),
                activeSpeaker: nil
            ),
        ],
        now: topoNow
    )
    let data = try await clientTransport.receive()
    if case .sitePresenceBatch(let batch) = try ArcCommandMessageCodec.parse(data: data) {
        ArcTopologyIngest.ingest(.sitePresenceBatch(batch), controller: controller, now: topoNow)
    }
    let row = controller.snapshot.rows.first(where: { $0.siteID == "site_27175" })
    #expect(row?.freshness.state == .online)
}

// MARK: - Helpers

private func sampleHeader(id: String) -> MessageHeader {
    MessageHeader(
        schemaVersion: 1,
        messageID: id,
        emittedAt: topoNow,
        bootID: "boot-topo",
        seq: 1,
        source: MessageSource(module: "test", version: "0"),
        correlationID: nil,
        requestID: nil
    )
}

private func labDirectorySnapshot(now: Date) -> DirectorySnapshot {
    DirectorySnapshot(
        kind: DirectorySnapshot.kind,
        header: sampleHeader(id: "dir-lab"),
        channels: MockDirectoryCatalog.defaultChannels(
            siteIDs: ["site_27175", "site_1999"],
            hubID: "hub_dispatch_1",
            now: now
        ),
        generatedAt: now,
        freshnessPolicy: ChannelFreshnessPolicy()
    )
}

private func loadTopologyFixture(_ name: String) throws -> Data {
    let base = name.replacingOccurrences(of: ".json", with: "")
    guard let url = Bundle.module.url(forResource: base, withExtension: "json", subdirectory: "Fixtures") else {
        throw NSError(domain: "TopologyTests", code: 1)
    }
    return try Data(contentsOf: url)
}

@Test func topologyScopeFailsClosedForUnlistedSites() {
    let allowed: Set<String> = ["site_a"]
    #expect(ArcTopologyPolicy.isAuthorized(siteID: "site_a", allowedSiteIDs: allowed))
    #expect(!ArcTopologyPolicy.isAuthorized(siteID: "site_b", allowedSiteIDs: allowed))
    #expect(!ArcTopologyPolicy.isAuthorized(siteID: "unprefixed", allowedSiteIDs: allowed))
    #expect(!ArcTopologyPolicy.isAuthorized(siteID: "anything", allowedSiteIDs: nil))
    #expect(!ArcTopologyPolicy.isAuthorized(siteID: "anything", allowedSiteIDs: []))
}

@Test @MainActor func topologyNilScopeDeniesAllSnapshotRows() {
    let directory = ArcDirectoryStore()
    let controller = ArcTopologyController()
    directory.applySnapshot(labDirectorySnapshot(now: topoNow), now: topoNow)
    controller.applyHubTelemetry(MockTopologyCatalog.defaultTelemetry(siteIDs: ["site_27175", "site_1999"], now: topoNow))
    #expect(controller.snapshot.rows.isEmpty)
    #expect(controller.snapshot.mapAnnotations.isEmpty)
}

@Test @MainActor func topologyEmptyScopeDeniesAllSnapshotRows() {
    let directory = ArcDirectoryStore()
    let controller = ArcTopologyController()
    controller.bind(directoryStore: directory, allowedSiteIDs: [])
    directory.applySnapshot(labDirectorySnapshot(now: topoNow), now: topoNow)
    controller.applyHubTelemetry(MockTopologyCatalog.defaultTelemetry(siteIDs: ["site_27175", "site_1999"], now: topoNow))
    #expect(controller.snapshot.rows.isEmpty)
}

@Test func topologyFilterTelemetryDropsPartiallyAuthorizedPeerEdge() {
    let telemetry = MockTopologyCatalog.defaultTelemetry(siteIDs: ["site_27175", "site_1999"], now: topoNow)
    let filtered = ArcTopologyPolicy.filterTelemetry(telemetry, allowedSiteIDs: ["site_27175"])
    #expect(filtered.peerLinks.isEmpty)
    #expect(filtered.publishedCoordinates.count == 1)
    #expect(filtered.publishedCoordinates.first?.siteID == "site_27175")
}

@Test func topologyFilterTelemetryDropsUnauthorizedCoordinates() {
    let telemetry = MockTopologyCatalog.defaultTelemetry(siteIDs: ["site_27175", "site_1999"], now: topoNow)
    let filtered = ArcTopologyPolicy.filterTelemetry(telemetry, allowedSiteIDs: ["site_1999"])
    #expect(filtered.publishedCoordinates.count == 1)
    #expect(filtered.publishedCoordinates.first?.siteID == "site_1999")
    #expect(!filtered.publishedCoordinates.contains(where: { $0.siteID == "site_27175" }))
}

@Test @MainActor func topologyScopeChangeAndClearEmptiesSnapshot() {
    let directory = ArcDirectoryStore()
    let controller = ArcTopologyController()
    controller.bind(directoryStore: directory)
    directory.applySnapshot(labDirectorySnapshot(now: topoNow), now: topoNow)
    controller.applyHubTelemetry(MockTopologyCatalog.defaultTelemetry(siteIDs: ["site_27175", "site_1999"], now: topoNow))
    #expect(!controller.snapshot.rows.isEmpty)

    controller.setAllowedSiteIDs([])
    #expect(controller.snapshot.rows.isEmpty)

    controller.setAllowedSiteIDs(["site_27175"])
    controller.applyHubTelemetry(MockTopologyCatalog.defaultTelemetry(siteIDs: ["site_27175", "site_1999"], now: topoNow))
    #expect(!controller.snapshot.rows.isEmpty)

    controller.clear()
    #expect(controller.snapshot.rows.isEmpty)
    #expect(controller.snapshot.mapAnnotations.isEmpty)
}

@Test @MainActor func topologyDiagnosticsExportOmitsCoordinatesAndGraphDetails() {
    let directory = ArcDirectoryStore()
    let controller = ArcTopologyController()
    let collector = ArcDiagnosticsCollector()
    controller.bind(directoryStore: directory)
    directory.applySnapshot(labDirectorySnapshot(now: topoNow), now: topoNow)
    controller.applyHubTelemetry(MockTopologyCatalog.defaultTelemetry(siteIDs: ["site_27175", "site_1999"], now: topoNow))
    #expect(!controller.snapshot.mapAnnotations.isEmpty)

    let doc = ArcDiagnosticsExporter.makeDocument(
        collector: collector,
        sessionSnapshot: ArcSessionSnapshot(phase: .active, selectedHubID: "hub_dispatch_1"),
        sessionBootID: "boot",
        bearerAuthorization: nil,
        topologyController: controller,
        now: topoNow
    )
  #expect(doc.topologySummary?.siteRowCount ?? 0 > 0)
  #expect(doc.topologySummary?.mapAnnotationCount ?? 0 > 0)
    let json = try! ArcDiagnosticsExporter.encodeJSON(doc)
    let text = String(data: json, encoding: .utf8)!
    #expect(!text.localizedCaseInsensitiveContains("latitude"))
    #expect(!text.localizedCaseInsensitiveContains("longitude"))
    #expect(!text.localizedCaseInsensitiveContains("peer_id"))
    #expect(!text.localizedCaseInsensitiveContains("remote_site_id"))
}


@Test @MainActor func topologyRecoversAfterClearOnFreshDirectorySnapshot() {
    let directory = ArcDirectoryStore()
    let controller = ArcTopologyController()
    controller.bind(directoryStore: directory)
    directory.applySnapshot(labDirectorySnapshot(now: topoNow), now: topoNow)
    controller.refresh(now: topoNow)
    #expect(!controller.snapshot.rows.isEmpty)

    // Disconnect/logout/Hub switch: data wiped and held empty (stale directory rows not shown).
    controller.clear()
    controller.refresh(now: topoNow)
    #expect(controller.snapshot.rows.isEmpty)

    // Reconnect: a fresh directory snapshot releases the hold and re-derives scope.
    directory.applySnapshot(labDirectorySnapshot(now: topoNow), now: topoNow)
    controller.syncDirectoryReadScopeIfNeeded()
    controller.refresh(now: topoNow)
    #expect(!controller.snapshot.rows.isEmpty)
}
