import Foundation
import Testing
@testable import ArcCommandSDK

@Test func workspaceSnapshotRoundTripJSON() throws {
    let snapshot = ArcWorkspaceSnapshot(
        networkProfileID: "club-a",
        favoriteChannelIDs: ["ch1"],
        manualMonitorChannelIDs: ["ch1", "ch2"],
        monitorMode: .priorityScan(channelOrder: ["ch1", "ch2"], dwellSeconds: 2, hangSeconds: 3, priorityChannelIDs: ["ch1"]),
        scanPaused: false,
        channelGains: [ArcWorkspaceChannelGainPayload(channelID: "ch1", volume: 0.5, isMuted: true)],
        layout: ArcWorkspaceDashboardLayout(listenVolume: 0.8, scanPresentation: "scanning"),
        rememberedTransmitChannelID: "ch2"
    )
    let data = try JSONEncoder().encode(snapshot)
    let decoded = try JSONDecoder().decode(ArcWorkspaceSnapshot.self, from: data)
    #expect(decoded.networkProfileID == "club-a")
    #expect(decoded.favoriteChannelIDs == ["ch1"])
    #expect(decoded.rememberedTransmitChannelID == "ch2")
}

@Test func workspaceLegacyCatalogV1Loads() throws {
    let json = """
    {
      "schema_version": 1,
      "network_profile_id": "legacy-net",
      "favorite_channel_ids": ["alpha"]
    }
    """.data(using: .utf8)!
    let catalog = try ArcWorkspaceMigration.decodeCatalog(data: json, expectedProfileID: "legacy-net")
    #expect(catalog.networkProfileID == "legacy-net")
    #expect(catalog.favoriteChannelIDs == ["alpha"])
    #expect(catalog.namedWorkspaces.isEmpty)
    #expect(catalog.schemaVersion == ArcWorkspaceSchema.current)
}

@Test @MainActor func workspaceStoreRoundTripPerProfile() throws {
    let store = InMemoryArcWorkspaceStore()
    var catalog = ArcWorkspaceProfileCatalog(
        networkProfileID: "net-1",
        favoriteChannelIDs: ["c1"],
        namedWorkspaces: []
    )
    let snapshot = ArcWorkspaceSnapshot(
        networkProfileID: "net-1",
        favoriteChannelIDs: ["c1"],
        manualMonitorChannelIDs: [],
        monitorMode: .idle,
        scanPaused: false,
        channelGains: [],
        layout: ArcWorkspaceDashboardLayout()
    )
    try ArcWorkspacePolicy.upsertNamedWorkspace(
        &catalog,
        workspace: ArcNamedWorkspace(id: "ws1", name: "Ops", updatedAt: Date(), snapshot: snapshot)
    )
    try store.saveCatalog(catalog)
    let loaded = try store.loadCatalog(networkProfileID: "net-1")
    #expect(loaded.namedWorkspaces.count == 1)
    #expect(loaded.namedWorkspaces[0].name == "Ops")
}

@Test @MainActor func workspaceNoCrossNetworkLeakage() throws {
    let store = InMemoryArcWorkspaceStore()
  try store.saveCatalog(ArcWorkspaceProfileCatalog(networkProfileID: "net-a", favoriteChannelIDs: ["a1"], namedWorkspaces: []))
  try store.saveCatalog(ArcWorkspaceProfileCatalog(networkProfileID: "net-b", favoriteChannelIDs: ["b1"], namedWorkspaces: []))
    let a = try store.loadCatalog(networkProfileID: "net-a")
    let b = try store.loadCatalog(networkProfileID: "net-b")
    #expect(a.favoriteChannelIDs == ["a1"])
    #expect(b.favoriteChannelIDs == ["b1"])
}

@Test @MainActor func workspaceRestoreDropsRemovedAndUnauthorizedNeverSetsTX() async throws {
    let directory = ArcDirectoryStore()
    let refs = [
        sampleChannel(id: "online-ch", ptt: true),
        sampleChannel(id: "deny-ch", ptt: true),
    ]
    directory.applySnapshot(workspaceLabSnapshot(channels: refs), now: Date())
    _ = directory.setTransmitDestination("online-ch", now: Date())

    let snapshot = ArcWorkspaceSnapshot(
        networkProfileID: "p1",
        favoriteChannelIDs: ["gone", "online-ch", "deny-ch"],
        manualMonitorChannelIDs: ["gone", "online-ch"],
        monitorMode: .singleChannel("gone"),
        scanPaused: false,
        channelGains: [],
        layout: ArcWorkspaceDashboardLayout(),
        rememberedTransmitChannelID: "gone"
    )
    let context = ArcWorkspaceChannelContext(
        knownChannelIDs: ["online-ch", "gone", "deny-ch"],
        transmitAuthorizedChannelIDs: ["online-ch"]
    )
    let result = ArcWorkspacePolicy.restoreSnapshot(snapshot, context: context, now: Date(), directory: directory)
    #expect(directory.transmitChannelID == nil)
    #expect(result.transmitWasStripped)
    #expect(result.transmitHintChannelID == nil)
    #expect(result.droppedChannels.contains(ArcWorkspaceChannelDrop(channelID: "gone", reason: .channelRemoved)))
    #expect(result.droppedChannels.contains {
        $0.channelID == "deny-ch" && $0.reason == .channelUnauthorized
    })
    #expect(result.appliedSnapshot.favoriteChannelIDs == ["online-ch"])
}

@Test @MainActor func workspaceRestoreTransmitHintWithoutAutoSelect() async throws {
    let directory = ArcDirectoryStore()
    let ref = sampleChannel(id: "ok", ptt: true)
    directory.applySnapshot(workspaceLabSnapshot(channels: [ref]), now: workspaceNow)
    let snapshot = ArcWorkspaceSnapshot(
        networkProfileID: "p1",
        favoriteChannelIDs: [],
        manualMonitorChannelIDs: ["ok"],
        monitorMode: .idle,
        scanPaused: false,
        channelGains: [],
        layout: ArcWorkspaceDashboardLayout(),
        rememberedTransmitChannelID: "ok"
    )
    let context = ArcWorkspaceChannelContext(knownChannelIDs: ["ok"])
    let result = ArcWorkspacePolicy.restoreSnapshot(snapshot, context: context, now: workspaceNow, directory: directory)
    #expect(directory.transmitChannelID == nil)
    #expect(result.transmitHintChannelID == "ok")
}

@Test @MainActor func workspaceCatalogBoundsEnforced() throws {
    let store = InMemoryArcWorkspaceStore()
    var catalog = ArcWorkspaceProfileCatalog(
        networkProfileID: "bounded",
        favoriteChannelIDs: [],
        namedWorkspaces: []
    )
    let snapshot = ArcWorkspaceSnapshot(
        networkProfileID: "bounded",
        favoriteChannelIDs: [],
        manualMonitorChannelIDs: [],
        monitorMode: .idle,
        scanPaused: false,
        channelGains: [],
        layout: ArcWorkspaceDashboardLayout()
    )
    for i in 0..<ArcWorkspaceLimits.maxNamedWorkspacesPerProfile {
        try ArcWorkspacePolicy.upsertNamedWorkspace(
            &catalog,
            workspace: ArcNamedWorkspace(
                id: "id-\(i)",
                name: "ws-\(i)",
                updatedAt: Date(),
                snapshot: snapshot
            )
        )
    }
    let overflow = ArcNamedWorkspace(
        id: "overflow",
        name: "overflow",
        updatedAt: Date(),
        snapshot: snapshot
    )
    #expect(throws: ArcWorkspaceStoreError.boundsExceeded) {
        try ArcWorkspacePolicy.upsertNamedWorkspace(&catalog, workspace: overflow)
    }
    _ = store
}

@Test @MainActor func workspaceControllerEndToEnd() async throws {
    let store = InMemoryArcWorkspaceStore()
    let workspace = ArcWorkspaceController(networkProfileID: "lab", store: store)
    try workspace.reloadFromDisk()
    let directory = ArcDirectoryStore()
    directory.applySnapshot(
        workspaceLabSnapshot(channels: [sampleChannel(id: "ch-a", ptt: true)]),
        now: Date()
    )
    _ = try workspace.toggleFavorite("ch-a")
    var session = ArcMonitorSession()
    session.manualMonitorIDs.insert("ch-a")
    _ = directory.setTransmitDestination("ch-a", now: Date())
    let saved = try workspace.captureNamedWorkspace(
        name: "Lab",
        session: session,
        layout: ArcWorkspaceDashboardLayout(listenVolume: 0.5),
        rememberedTransmitChannelID: directory.transmitChannelID
    )
    directory.setTransmitDestination(nil, now: Date())
    let monitor = ArcMonitorController()
    monitor.bind(directoryStore: directory, coordinator: nil)
    let restored = try await workspace.restoreNamedWorkspace(
        id: saved.id,
        context: ArcWorkspaceChannelContext(knownChannelIDs: ["ch-a"]),
        directory: directory,
        monitor: monitor,
        now: Date()
    )
    #expect(restored.appliedSnapshot.layout.listenVolume == 0.5)
    #expect(directory.transmitChannelID == nil)
    #expect(directory.monitorChannelIDs.contains("ch-a"))
    #expect(workspace.isFavorite("ch-a"))
}

private let workspaceNow = Date(timeIntervalSince1970: 1_735_603_200)

private func sampleChannel(id: String, ptt: Bool) -> ChannelRef {
    ChannelRef(
        channelID: id,
        siteID: "site",
        label: id,
        talkgroupID: 1,
        serviceClass: .amateur,
        pttAllowed: ptt,
        state: .online,
        lastSeenAt: workspaceNow
    )
}

private func workspaceLabSnapshot(channels: [ChannelRef]) -> DirectorySnapshot {
    DirectorySnapshot(
        kind: DirectorySnapshot.kind,
        header: MessageHeader(
            schemaVersion: ArcCommandConstants.schemaVersion,
            messageID: "wstest000000000000000000001",
            emittedAt: workspaceNow,
            bootID: "boot000000000000000000000001",
            seq: 1,
            source: MessageSource(module: "test", version: "0")
        ),
        channels: channels,
        generatedAt: workspaceNow,
        freshnessPolicy: ChannelFreshnessPolicy()
    )
}