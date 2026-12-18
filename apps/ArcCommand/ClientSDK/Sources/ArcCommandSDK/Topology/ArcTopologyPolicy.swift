import Foundation

public enum ArcTopologyPolicy {
    public static func freshnessIndicator(for state: ChannelState) -> ArcTopologyFreshnessIndicator {
        switch state {
        case .online:
            return ArcTopologyFreshnessIndicator(state: .online, statusLabel: "Live", systemImageName: "checkmark.circle")
        case .degraded:
            return ArcTopologyFreshnessIndicator(state: .degraded, statusLabel: "Degraded", systemImageName: "exclamationmark.circle")
        case .stale:
            return ArcTopologyFreshnessIndicator(state: .stale, statusLabel: "Stale", systemImageName: "clock")
        case .offline:
            return ArcTopologyFreshnessIndicator(state: .offline, statusLabel: "Offline", systemImageName: "xmark.circle")
        case .unknown:
            return ArcTopologyFreshnessIndicator(state: .unknown, statusLabel: "Unknown", systemImageName: "questionmark.circle")
        }
    }

    public static func resolveSiteState(
        siteID: String,
        presenceBySite: [String: SitePresenceRow],
        channelsBySite: [String: [ChannelRef]],
        now: Date,
        policy: ChannelFreshnessPolicy
    ) -> ChannelState {
        if let row = presenceBySite[siteID] {
            return resolvedPresenceState(row: row, now: now, policy: policy)
        }
        let channels = channelsBySite[siteID] ?? []
        guard !channels.isEmpty else { return .unknown }
        let states = channels.map { ArcDirectoryPolicy.resolvedState(for: $0, now: now, policy: policy) }
        return aggregateChannelStates(states)
    }

    public static func resolvedPresenceState(
        row: SitePresenceRow,
        now: Date,
        policy: ChannelFreshnessPolicy
    ) -> ChannelState {
        if row.state == .offline {
            return .offline
        }
        return ArcCommandPolicy.channelStateFromLastSeen(
            lastSeenAt: row.lastSeenAt,
            now: now,
            policy: policy
        )
    }

    public static func aggregateChannelStates(_ states: [ChannelState]) -> ChannelState {
        if states.contains(.offline) { return .offline }
        if states.contains(.unknown) { return .unknown }
        if states.contains(.stale) { return .stale }
        if states.contains(.degraded) { return .degraded }
        if states.contains(.online) { return .online }
        return .unknown
    }

    public static func isAuthorized(siteID: String, allowedSiteIDs: Set<String>?) -> Bool {
        guard let allowedSiteIDs else { return false }
        return allowedSiteIDs.contains(siteID)
    }

    public static func filterTelemetry(
        _ telemetry: ArcHubTopologyTelemetry,
        allowedSiteIDs: Set<String>?
    ) -> ArcHubTopologyTelemetry {
        guard let allowedSiteIDs else {
            return ArcHubTopologyTelemetry(
                peerLinks: [],
                publishedCoordinates: [],
                generatedAt: telemetry.generatedAt
            )
        }
        let peers = telemetry.peerLinks.filter {
            allowedSiteIDs.contains($0.localSiteID) && allowedSiteIDs.contains($0.remoteSiteID)
        }
        let coords = telemetry.publishedCoordinates.filter { allowedSiteIDs.contains($0.siteID) }
        return ArcHubTopologyTelemetry(
            peerLinks: peers,
            publishedCoordinates: coords,
            generatedAt: telemetry.generatedAt
        )
    }

    /// Count-only topology slice for default diagnostic exports (no coordinates, peers, or graph edges).
    public static func diagnosticsSummary(from snapshot: ArcTopologySnapshot) -> ArcTopologyDiagnosticsSummary {
        var sites = 0
        var peers = 0
        var bridges = 0
        for row in snapshot.rows {
            switch row.kind {
            case .site: sites += 1
            case .peer: peers += 1
            case .bridge: bridges += 1
            }
        }
        return ArcTopologyDiagnosticsSummary(
            siteRowCount: sites,
            peerRowCount: peers,
            bridgeRowCount: bridges,
            mapAnnotationCount: snapshot.mapAnnotations.count
        )
    }

    /// Published repeater coordinates only — never derive map points from `ClientPresence` or `SpeakerIdentity`.
    public static func mapAnnotations(
        coordinates: [ArcPublishedSiteCoordinate],
        siteTitles: [String: String],
        siteStates: [String: ChannelState],
        policy _: ChannelFreshnessPolicy
    ) -> [ArcTopologyMapAnnotation] {
        coordinates.map { coord in
            let title = coord.displayLabel ?? siteTitles[coord.siteID] ?? coord.siteID
            let state = siteStates[coord.siteID] ?? .unknown
            let freshness = freshnessIndicator(for: state)
            let a11y = "\(title), published site location, \(freshness.statusLabel)"
            return ArcTopologyMapAnnotation(
                id: "map-\(coord.siteID)",
                title: title,
                latitude: coord.latitude,
                longitude: coord.longitude,
                freshness: freshness,
                accessibilityLabel: a11y
            )
        }
    }

    public static func buildSnapshot(
        channels: [String: ChannelRef],
        presenceRows: [SitePresenceRow],
        telemetry: ArcHubTopologyTelemetry?,
        allowedSiteIDs: Set<String>?,
        now: Date,
        policy: ChannelFreshnessPolicy
    ) -> ArcTopologySnapshot {
        let filteredTelemetry = telemetry.map { filterTelemetry($0, allowedSiteIDs: allowedSiteIDs) }
        var presenceBySite: [String: SitePresenceRow] = [:]
        for row in presenceRows where isAuthorized(siteID: row.siteID, allowedSiteIDs: allowedSiteIDs) {
            presenceBySite[row.siteID] = row
        }

        var channelsBySite: [String: [ChannelRef]] = [:]
        for ref in channels.values where isAuthorized(siteID: ref.siteID, allowedSiteIDs: allowedSiteIDs) {
            channelsBySite[ref.siteID, default: []].append(ref)
        }

        var siteStates: [String: ChannelState] = [:]
        var siteTitles: [String: String] = [:]
        for (siteID, siteChannels) in channelsBySite {
            siteStates[siteID] = resolveSiteState(
                siteID: siteID,
                presenceBySite: presenceBySite,
                channelsBySite: channelsBySite,
                now: now,
                policy: policy
            )
            siteTitles[siteID] = siteChannels.first(where: { $0.channelID.hasSuffix(".main") })?.label
                ?? siteChannels.sorted(by: { $0.label < $1.label }).first?.label
                ?? siteID
        }

        var rows: [ArcTopologyListRow] = []
        let sortedSiteIDs = siteStates.keys.sorted()
        for siteID in sortedSiteIDs {
            let state = siteStates[siteID] ?? .unknown
            rows.append(
                ArcTopologyListRow(
                    id: "site-\(siteID)",
                    kind: .site,
                    title: siteTitles[siteID] ?? siteID,
                    subtitle: siteID,
                    freshness: freshnessIndicator(for: state),
                    siteID: siteID
                )
            )
        }

        for ref in channels.values
            where isAuthorized(siteID: ref.siteID, allowedSiteIDs: allowedSiteIDs)
            && ArcDirectoryPolicy.isIPOnlyEndpoint(
                label: ref.label,
                frequencySummary: ArcDirectoryPolicy.frequencySummary(fromLabel: ref.label)
            )
        {
            let state = ArcDirectoryPolicy.resolvedState(for: ref, now: now, policy: policy)
            rows.append(
                ArcTopologyListRow(
                    id: "bridge-\(ref.channelID)",
                    kind: .bridge,
                    title: ref.label,
                    subtitle: ref.siteID,
                    freshness: freshnessIndicator(for: state),
                    siteID: ref.siteID
                )
            )
        }

        if let filteredTelemetry {
            for peer in filteredTelemetry.peerLinks.sorted(by: { $0.remoteLabel < $1.remoteLabel }) {
                let state: ChannelState
                if peer.lastSeenAt != nil {
                    state = ArcCommandPolicy.channelStateFromLastSeen(
                        lastSeenAt: peer.lastSeenAt!,
                        now: now,
                        policy: policy
                    )
                } else {
                    state = peer.state
                }
                rows.append(
                    ArcTopologyListRow(
                        id: "peer-\(peer.peerID)",
                        kind: .peer,
                        title: peer.remoteLabel,
                        subtitle: "\(peer.localSiteID) ↔ \(peer.remoteSiteID)",
                        freshness: freshnessIndicator(for: state),
                        siteID: peer.localSiteID
                    )
                )
            }
        }

        let annotations: [ArcTopologyMapAnnotation]
        if let coords = filteredTelemetry?.publishedCoordinates {
            annotations = mapAnnotations(
                coordinates: coords,
                siteTitles: siteTitles,
                siteStates: siteStates,
                policy: policy
            )
        } else {
            annotations = []
        }

        return ArcTopologySnapshot(
            rows: rows,
            mapAnnotations: annotations,
            generatedAt: filteredTelemetry?.generatedAt ?? presenceRows.last?.lastSeenAt
        )
    }
}