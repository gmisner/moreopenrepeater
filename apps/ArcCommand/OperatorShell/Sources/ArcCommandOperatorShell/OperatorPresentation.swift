import ArcCommandDesignSystem
import ArcCommandSDK
import Foundation

/// Maps SDK/session state into design-system fixtures (#527). Pure helpers for unit tests.
public enum OperatorPresentation {
    public enum SessionMode: Equatable, Sendable {
        case disconnected
        case connected
        case receiveOnly
    }

    public static func sessionMode(
        phase: ArcConnectionPhase,
        sessionScopes: Set<LeaseScope>
    ) -> SessionMode {
        switch phase {
        case .active:
            if sessionScopes.contains(.pttRequest) {
                return .connected
            }
            return .receiveOnly
        default:
            return .disconnected
        }
    }

    public static func networkHealth(
        phase: ArcConnectionPhase,
        sessionMode: SessionMode
    ) -> ArcNetworkHealth {
        networkHealth(
            quality: ArcConnectionQualityPresentation.summarize(
                sessionPhase: phase,
                diagnostics: ArcDiagnosticsSnapshot(),
                now: Date()
            ),
            sessionMode: sessionMode
        )
    }

    public static func networkHealth(
        quality: ArcConnectionQualityPresentation.Summary,
        sessionMode: SessionMode
    ) -> ArcNetworkHealth {
        switch quality.band {
        case .good:
            return sessionMode == .receiveOnly ? .degraded : .healthy
        case .impaired, .unknown:
            return .degraded
        case .offline:
            return .offline
        }
    }

    public static func connectionQuality(
        sessionSnapshot: ArcSessionSnapshot,
        diagnostics: ArcDiagnosticsSnapshot,
        sessionMode: SessionMode,
        now: Date
    ) -> ArcConnectionQualityPresentation.Summary {
        ArcConnectionQualityPresentation.summarize(
            sessionPhase: sessionSnapshot.phase,
            diagnostics: diagnostics,
            now: now
        )
    }

    public static func pttPhase(
        connectionPhase: ArcConnectionPhase,
        presentation: ArcPTTPresentationPhase,
        isReceiveOnly: Bool,
        hasTransmitDestination: Bool,
        destinationBlocked: Bool
    ) -> ArcPTTPhase {
        if connectionPhase != .active { return .offline }
        if isReceiveOnly { return .offline }
        if !hasTransmitDestination || destinationBlocked { return .stale }
        switch presentation {
        case .idle: return .idle
        case .requesting: return .request
        case .granted: return .granted
        case .denied: return .denied
        }
    }

    /// Confirmed TX styling only after hub grant — never on request alone.
    public static func localActivity(
        ptt: ArcPTTPresentationPhase,
        channelID: String?,
        activeSpeakerChannelID: String?
    ) -> ArcRadioActivity {
        if case .granted = ptt, channelID != nil {
            return .transmittingConfirmed
        }
        if let activeSpeakerChannelID, channelID == activeSpeakerChannelID {
            return .receiving
        }
        return .idle
    }

    public static func channelFixture(
        ref: ChannelRef,
        isMonitor: Bool,
        isTransmitDestination: Bool,
        activity: ArcRadioActivity
    ) -> ArcChannelFixture {
        let freq =
            ArcDirectoryPolicy.frequencySummary(fromLabel: ref.label)
            ?? (ArcDirectoryPolicy.isIPOnlyEndpoint(label: ref.label, frequencySummary: nil) ? "IP bridge" : "—")
        return ArcChannelFixture(
            id: ref.channelID,
            name: ref.label,
            frequencyLabel: freq,
            activity: activity,
            isSelected: isTransmitDestination || isMonitor
        )
    }

    public static func speakerFixture(
        identity: SpeakerIdentity?,
        localOperatorSubject: String?
    ) -> ArcSpeakerFixture? {
        guard let identity else { return nil }
        let callsign = identity.callsign ?? "Unknown"
        let isLocal = identity.speakerRef.contains("local") // opaque ref; lab heuristic only
        return ArcSpeakerFixture(
            callsign: callsign,
            displayName: identity.displayName,
            isLocal: isLocal
        )
    }

    public static func scanState(from session: ArcMonitorSession) -> ArcScanState {
        switch session.mode {
        case .traditionalScan, .priorityScan:
            return session.scanPaused ? .paused : .scanning
        default:
            return .stopped
        }
    }

    public static func speakerAccessibilityLabel(identity: SpeakerIdentity) -> String {
        var parts = ["Active speaker reference \(identity.speakerRef)"]
        if let callsign = identity.callsign { parts.append(callsign) }
        if let name = identity.displayName { parts.append(name) }
        parts.append("Receiving")
        return parts.joined(separator: ", ")
    }

    public static func topologyRows(from snapshot: ArcTopologySnapshot) -> [ArcTopologyListRow] {
        ArcTopologyPresentation.listRows(from: snapshot)
    }

    public static func topologyMapAnnotations(from snapshot: ArcTopologySnapshot) -> [ArcTopologyMapAnnotation] {
        ArcTopologyPresentation.mapAnnotations(from: snapshot)
    }

    public static func activityStrip(
        from records: [ArcTransmissionHistoryRecord],
        limit: Int,
        now: Date
    ) -> [OperatorActivityEvent] {
        let items = ArcTransmissionHistoryPresentation.stripItems(from: records, limit: limit, now: now)
        if items.isEmpty { return OperatorActivityEvent.labSample }
        return items.map {
            OperatorActivityEvent(
                id: $0.id,
                timeLabel: $0.timeLabel,
                kindLabel: $0.kindLabel,
                durationLabel: $0.durationLabel,
                barFill: $0.barFill
            )
        }
    }
}

public struct OperatorActivityEvent: Identifiable, Equatable, Sendable {
    public var id: String
    public var timeLabel: String
    public var kindLabel: String
    public var durationLabel: String
    public var barFill: Double

    public init(
        id: String,
        timeLabel: String,
        kindLabel: String,
        durationLabel: String,
        barFill: Double
    ) {
        self.id = id
        self.timeLabel = timeLabel
        self.kindLabel = kindLabel
        self.durationLabel = durationLabel
        self.barFill = barFill
    }

    public static let labSample: [OperatorActivityEvent] = [
        OperatorActivityEvent(id: "1", timeLabel: "20:00", kindLabel: "Kerchunk", durationLabel: "0.8s", barFill: 0.2),
        OperatorActivityEvent(id: "2", timeLabel: "19:58", kindLabel: "QSO", durationLabel: "12s", barFill: 0.85),
        OperatorActivityEvent(id: "3", timeLabel: "19:55", kindLabel: "ID", durationLabel: "2s", barFill: 0.35),
    ]
}