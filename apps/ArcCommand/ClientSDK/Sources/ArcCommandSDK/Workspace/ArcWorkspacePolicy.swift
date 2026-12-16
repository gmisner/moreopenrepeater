import Foundation

public enum ArcWorkspacePolicy {
    // MARK: - Capture

    public static func captureSnapshot(
        networkProfileID: String,
        favorites: Set<String>,
        session: ArcMonitorSession,
        layout: ArcWorkspaceDashboardLayout,
        rememberedTransmitChannelID: String?
    ) -> ArcWorkspaceSnapshot {
        ArcWorkspaceSnapshot(
            networkProfileID: networkProfileID,
            favoriteChannelIDs: favorites.sorted(),
            manualMonitorChannelIDs: session.manualMonitorIDs.sorted(),
            monitorMode: encodeMonitorMode(session.mode),
            scanPaused: session.scanPaused,
            channelGains: session.channelGains.map { id, gain in
                ArcWorkspaceChannelGainPayload(channelID: id, volume: gain.volume, isMuted: gain.isMuted)
            }.sorted { $0.channelID < $1.channelID },
            layout: layout,
            rememberedTransmitChannelID: rememberedTransmitChannelID
        )
    }

    public static func encodeMonitorMode(_ mode: ArcMonitorMode) -> ArcWorkspaceMonitorModePayload {
        switch mode {
        case .idle:
            return .idle
        case .singleChannel(let id):
            return .singleChannel(id)
        case .traditionalScan(let plan):
            return .traditionalScan(
                channelOrder: plan.channelOrder,
                dwellSeconds: plan.dwellSeconds,
                hangSeconds: plan.hangSeconds
            )
        case .priorityScan(let plan, let priorities):
            return .priorityScan(
                channelOrder: plan.channelOrder,
                dwellSeconds: plan.dwellSeconds,
                hangSeconds: plan.hangSeconds,
                priorityChannelIDs: priorities.sorted()
            )
        case .visualOnly(let ids):
            return .visualOnly(ids.sorted())
        }
    }

    // MARK: - Restore

    @MainActor
    public static func restoreSnapshot(
        _ raw: ArcWorkspaceSnapshot,
        context: ArcWorkspaceChannelContext,
        now: Date,
        directory: ArcDirectoryStore
    ) -> ArcWorkspaceRestoreResult {
        let migrated = migrate(snapshot: raw)
        guard migrated.networkProfileID == raw.networkProfileID else {
            preconditionFailure("profile id mismatch in restore")
        }

        var drops: [ArcWorkspaceChannelDrop] = []
        func filterIDs(_ ids: [String], includeUnauthorized: Bool) -> [String] {
            ids.compactMap { id in
                if !context.knownChannelIDs.contains(id) {
                    drops.append(ArcWorkspaceChannelDrop(channelID: id, reason: .channelUnknown))
                    return nil
                }
                if directory.channels[id] == nil {
                    drops.append(ArcWorkspaceChannelDrop(channelID: id, reason: .channelRemoved))
                    return nil
                }
                if includeUnauthorized, !context.isAuthorizedForWorkspace(id) {
                    drops.append(ArcWorkspaceChannelDrop(channelID: id, reason: .channelUnauthorized))
                    return nil
                }
                return id
            }
        }

        let favorites = Array(filterIDs(migrated.favoriteChannelIDs, includeUnauthorized: true).prefix(ArcWorkspaceLimits.maxFavoritesPerProfile))
        let monitors = Array(filterIDs(migrated.manualMonitorChannelIDs, includeUnauthorized: false).prefix(ArcWorkspaceLimits.maxManualMonitorsPerSnapshot))
        let gains = migrated.channelGains.filter { payload in
            guard context.knownChannelIDs.contains(payload.channelID),
                  directory.channels[payload.channelID] != nil
            else {
                drops.append(ArcWorkspaceChannelDrop(channelID: payload.channelID, reason: .channelUnknown))
                return false
            }
            return true
        }
        let boundedGains = Array(gains.prefix(ArcWorkspaceLimits.maxChannelGainsPerSnapshot))

        let sanitizedMode = sanitizeMonitorMode(migrated.monitorMode, context: context, directory: directory, drops: &drops)
        var sanitized = migrated
        sanitized.favoriteChannelIDs = favorites
        sanitized.manualMonitorChannelIDs = monitors
        sanitized.monitorMode = sanitizedMode
        sanitized.channelGains = boundedGains
        sanitized.rememberedTransmitChannelID = nil

        var transmitHint: String?
        var transmitStripped = false
        if let remembered = migrated.rememberedTransmitChannelID {
            transmitStripped = true
            drops.append(ArcWorkspaceChannelDrop(channelID: remembered, reason: .transmitNeverRestored))
            if context.knownChannelIDs.contains(remembered),
               directory.channels[remembered] != nil,
               context.isAuthorizedForWorkspace(remembered),
               directory.canTransmit(to: remembered, now: now)
            {
                transmitHint = remembered
            }
        }

        directory.setTransmitDestination(nil, now: now)

        return ArcWorkspaceRestoreResult(
            appliedSnapshot: sanitized,
            droppedChannels: drops,
            transmitHintChannelID: transmitHint,
            transmitWasStripped: transmitStripped
        )
    }

    public static func applyRestoredMonitorState(
        _ snapshot: ArcWorkspaceSnapshot,
        to session: inout ArcMonitorSession,
        capabilities: ArcHubMonitorCapabilities
    ) {
        session.applyCapabilities(capabilities)
        session.setMode(decodeMonitorMode(snapshot.monitorMode))
        session.manualMonitorIDs = Set(snapshot.manualMonitorChannelIDs)
        session.setScanPaused(snapshot.scanPaused)
        session.channelGains = Dictionary(
            uniqueKeysWithValues: snapshot.channelGains.map {
                ($0.channelID, ChannelMonitorGain(volume: $0.volume, isMuted: $0.isMuted))
            }
        )
    }

    public static func decodeMonitorMode(_ payload: ArcWorkspaceMonitorModePayload) -> ArcMonitorMode {
        switch payload {
        case .idle:
            return .idle
        case .singleChannel(let id):
            return .singleChannel(id)
        case .traditionalScan(let order, let dwell, let hang):
            return .traditionalScan(ScanPlan(channelOrder: order, dwellSeconds: dwell, hangSeconds: hang))
        case .priorityScan(let order, let dwell, let hang, let priorities):
            return .priorityScan(
                ScanPlan(channelOrder: order, dwellSeconds: dwell, hangSeconds: hang),
                priorityChannelIDs: Set(priorities)
            )
        case .visualOnly(let ids):
            return .visualOnly(Set(ids))
        }
    }

  // MARK: - Catalog helpers

    public static func trimCatalog(_ catalog: ArcWorkspaceProfileCatalog) -> ArcWorkspaceProfileCatalog {
        var next = catalog
        next.favoriteChannelIDs = Array(catalog.favoriteChannelIDs.prefix(ArcWorkspaceLimits.maxFavoritesPerProfile))
        next.namedWorkspaces = Array(catalog.namedWorkspaces.prefix(ArcWorkspaceLimits.maxNamedWorkspacesPerProfile))
        return next
    }

    public static func upsertNamedWorkspace(
        _ catalog: inout ArcWorkspaceProfileCatalog,
        workspace: ArcNamedWorkspace
    ) throws {
        guard catalog.networkProfileID == workspace.snapshot.networkProfileID else {
            throw ArcWorkspaceStoreError.profileMismatch
        }
        guard workspace.name.count <= ArcWorkspaceLimits.maxWorkspaceNameLength else {
            throw ArcWorkspaceStoreError.boundsExceeded
        }
        if let idx = catalog.namedWorkspaces.firstIndex(where: { $0.id == workspace.id }) {
            catalog.namedWorkspaces[idx] = workspace
        } else {
            guard catalog.namedWorkspaces.count < ArcWorkspaceLimits.maxNamedWorkspacesPerProfile else {
                throw ArcWorkspaceStoreError.boundsExceeded
            }
            catalog.namedWorkspaces.append(workspace)
        }
        catalog.namedWorkspaces.sort { $0.name.localizedCaseInsensitiveCompare($1.name) == .orderedAscending }
    }

    // MARK: - Migration / sanitization

    public static func migrate(snapshot: ArcWorkspaceSnapshot) -> ArcWorkspaceSnapshot {
        var next = snapshot
        if next.schemaVersion < ArcWorkspaceSchema.current {
            next.schemaVersion = ArcWorkspaceSchema.current
        }
        return next
    }

    public static func migrate(catalog: ArcWorkspaceProfileCatalog) -> ArcWorkspaceProfileCatalog {
        var next = catalog
        if next.schemaVersion < 1 {
            next.schemaVersion = 1
        }
        if next.schemaVersion < ArcWorkspaceSchema.current {
            next.schemaVersion = ArcWorkspaceSchema.current
        }
        return trimCatalog(next)
    }

    @MainActor
    private static func sanitizeMonitorMode(
        _ mode: ArcWorkspaceMonitorModePayload,
        context: ArcWorkspaceChannelContext,
        directory: ArcDirectoryStore,
        drops: inout [ArcWorkspaceChannelDrop]
    ) -> ArcWorkspaceMonitorModePayload {
        func keep(_ id: String) -> Bool {
            guard context.knownChannelIDs.contains(id), directory.channels[id] != nil else {
                drops.append(ArcWorkspaceChannelDrop(channelID: id, reason: .channelUnknown))
                return false
            }
            return true
        }

        switch mode {
        case .idle:
            return .idle
        case .singleChannel(let id):
            return keep(id) ? .singleChannel(id) : .idle
        case .traditionalScan(let order, let dwell, let hang):
            let filtered = Array(order.filter(keep).prefix(ArcWorkspaceLimits.maxScanOrderLength))
            return filtered.isEmpty ? .idle : .traditionalScan(channelOrder: filtered, dwellSeconds: dwell, hangSeconds: hang)
        case .priorityScan(let order, let dwell, let hang, let priorities):
            let filteredOrder = Array(order.filter(keep).prefix(ArcWorkspaceLimits.maxScanOrderLength))
            let filteredPri = priorities.filter(keep)
            if filteredOrder.isEmpty { return .idle }
            return .priorityScan(
                channelOrder: filteredOrder,
                dwellSeconds: dwell,
                hangSeconds: hang,
                priorityChannelIDs: filteredPri
            )
        case .visualOnly(let ids):
            let filtered = ids.filter(keep)
            return filtered.isEmpty ? .idle : .visualOnly(filtered)
        }
    }
}