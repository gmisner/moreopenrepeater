import ArcCommandDesignSystem
import ArcCommandSDK
import Foundation

/// Maps SDK / directory state into design-system fixtures (#528).
public enum ArcDispatchPresentation: Sendable {
    public static func availability(for state: ChannelState) -> ArcChannelAvailability {
        switch state {
        case .online: .online
        case .degraded: .stale
        case .stale: .stale
        case .offline: .offline
        case .unknown: .unavailable
        }
    }

    /// Confirmed TX activity only when hub granted PTT **and** this tile is the explicit TX destination.
    public static func tileActivity(
        channelID: String,
        observedActivity: ArcRadioActivity,
        ptt: ArcPTTPresentationPhase,
        transmitChannelID: String?
    ) -> ArcRadioActivity {
        guard let transmitChannelID, channelID == transmitChannelID else {
            return observedActivity == .transmittingConfirmed ? .receiving : observedActivity
        }
        if case .granted = ptt {
            return .transmittingConfirmed
        }
        if observedActivity == .transmittingConfirmed {
            return .receiving
        }
        return observedActivity
    }

    public static func showsConfirmedTransmit(
        channelID: String,
        ptt: ArcPTTPresentationPhase,
        transmitChannelID: String?
    ) -> Bool {
        tileActivity(
            channelID: channelID,
            observedActivity: .transmittingConfirmed,
            ptt: ptt,
            transmitChannelID: transmitChannelID
        ) == .transmittingConfirmed
    }

    public static func pttPhase(
        snapshot: ArcSessionSnapshot,
        hubStale: Bool
    ) -> ArcPTTPhase {
        if hubStale { return .stale }
        switch snapshot.phase {
        case .disconnected, .failed:
            return .offline
        case .unsupportedProtocol:
            return .offline
        default:
            break
        }
        switch snapshot.ptt {
        case .idle:
            return .idle
        case .requesting:
            return .request
        case .granted:
            return .granted
        case .denied:
            return .denied
        }
    }

    public static func topologyRows(from snapshot: ArcTopologySnapshot) -> [ArcTopologyListRow] {
        ArcTopologyPresentation.listRows(from: snapshot)
    }

    public static func networkHealth(
        snapshot: ArcSessionSnapshot,
        hubStale: Bool
    ) -> ArcNetworkHealth {
        networkHealth(quality: connectionQuality(snapshot: snapshot, diagnostics: ArcDiagnosticsSnapshot(), hubStale: hubStale, now: Date()))
    }

    public static func networkHealth(quality: ArcConnectionQualityPresentation.Summary) -> ArcNetworkHealth {
        switch quality.band {
        case .good: .healthy
        case .impaired, .unknown: .degraded
        case .offline: .offline
        }
    }

    public static func connectionQuality(
        snapshot: ArcSessionSnapshot,
        diagnostics: ArcDiagnosticsSnapshot,
        hubStale: Bool,
        now: Date
    ) -> ArcConnectionQualityPresentation.Summary {
        ArcConnectionQualityPresentation.summarize(
            sessionPhase: snapshot.phase,
            diagnostics: diagnostics,
            hubStale: hubStale,
            now: now
        )
    }

    public static func channelFixture(
        ref: ChannelRef,
        frequencyLabel: String,
        activity: ArcRadioActivity,
        monitorIDs: Set<String>,
        transmitChannelID: String?,
        selectedChannelID: String?
    ) -> ArcChannelFixture {
        ArcChannelFixture(
            id: ref.channelID,
            name: ref.label,
            frequencyLabel: frequencyLabel,
            activity: activity,
            availability: availability(for: ref.state),
            isMonitoring: monitorIDs.contains(ref.channelID),
            isTransmitDestination: transmitChannelID == ref.channelID,
            isSelected: selectedChannelID == ref.channelID
        )
    }

    public static func frequencyLabel(for ref: ChannelRef) -> String {
        if let summary = ArcDirectoryPolicy.frequencySummary(fromLabel: ref.label) {
            return summary
        }
        if ArcDirectoryPolicy.isIPOnlyEndpoint(label: ref.label, frequencySummary: nil) {
            return "IP bridge"
        }
        return "TG \(ref.talkgroupID)"
    }

    public static func activityTimeline(
        from records: [ArcTransmissionHistoryRecord],
        limit: Int
    ) -> [ArcActivityTimelineEntry] {
        ArcTransmissionHistoryPresentation.timelineItems(from: records, limit: limit).map { item in
            let activity: ArcRadioActivity = {
                if item.showsConfirmedTransmit { return .transmittingConfirmed }
                if item.showsReceiving { return .receiving }
                return .idle
            }()
            return ArcActivityTimelineEntry(
                id: item.id,
                channelName: item.channelName,
                summary: item.summary,
                occurredAt: item.occurredAt,
                activity: activity
            )
        }
    }
}