import Foundation
import ArcCommandWatchCompanion

enum WatchHTTPSReadDates {
    static func parse(_ raw: String) -> Date? {
        let fractional = ISO8601DateFormatter()
        fractional.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        if let d = fractional.date(from: raw) { return d }
        let plain = ISO8601DateFormatter()
        plain.formatOptions = [.withInternetDateTime]
        return plain.date(from: raw)
    }

    static func format(_ date: Date) -> String {
        let fractional = ISO8601DateFormatter()
        fractional.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return fractional.string(from: date)
    }
}

public struct WatchHTTPSReadPayload: Sendable, Equatable {
    public var emittedAt: Date
    public var hubID: String
    public var profileID: String?
    public var connectionPhase: String
    public var staleAfterSeconds: TimeInterval
    public var offlineAfterSeconds: TimeInterval
    public var channels: [ArcWatchChannelRow]
    public var activeSpeaker: ArcWatchActiveSpeakerPayload?
    public var monitorTelemetry: ArcWatchMonitorTelemetryPayload?
    public var historyTail: [ArcWatchHistoryTailRow]
    public var pttPhaseLabel: String

    enum CodingKeys: String, CodingKey {
        case emittedAt = "emitted_at"
        case hubID = "hub_id"
        case profileID = "profile_id"
        case connectionPhase = "connection_phase"
        case staleAfterSeconds = "stale_after_s"
        case offlineAfterSeconds = "offline_after_s"
        case channels
        case activeSpeaker = "active_speaker"
        case monitorTelemetry = "monitor_telemetry"
        case historyTail = "history_tail"
        case pttPhaseLabel = "ptt_phase"
    }

    public init(
        emittedAt: Date,
        hubID: String,
        profileID: String?,
        connectionPhase: String,
        staleAfterSeconds: TimeInterval,
        offlineAfterSeconds: TimeInterval,
        channels: [ArcWatchChannelRow],
        activeSpeaker: ArcWatchActiveSpeakerPayload?,
        monitorTelemetry: ArcWatchMonitorTelemetryPayload?,
        historyTail: [ArcWatchHistoryTailRow],
        pttPhaseLabel: String
    ) {
        self.emittedAt = emittedAt
        self.hubID = hubID
        self.profileID = profileID
        self.connectionPhase = connectionPhase
        self.staleAfterSeconds = staleAfterSeconds
        self.offlineAfterSeconds = offlineAfterSeconds
        self.channels = channels
        self.activeSpeaker = activeSpeaker
        self.monitorTelemetry = monitorTelemetry
        self.historyTail = historyTail
        self.pttPhaseLabel = pttPhaseLabel
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        let emittedRaw = try container.decode(String.self, forKey: .emittedAt)
        guard let parsed = WatchHTTPSReadDates.parse(emittedRaw) else {
            throw DecodingError.dataCorruptedError(forKey: .emittedAt, in: container, debugDescription: emittedRaw)
        }
        emittedAt = parsed
        hubID = try container.decode(String.self, forKey: .hubID)
        profileID = try container.decodeIfPresent(String.self, forKey: .profileID)
        connectionPhase = try container.decode(String.self, forKey: .connectionPhase)
        staleAfterSeconds = try container.decode(TimeInterval.self, forKey: .staleAfterSeconds)
        offlineAfterSeconds = try container.decode(TimeInterval.self, forKey: .offlineAfterSeconds)
        channels = try container.decode([ArcWatchChannelRow].self, forKey: .channels)
        activeSpeaker = try container.decodeIfPresent(ArcWatchActiveSpeakerPayload.self, forKey: .activeSpeaker)
        monitorTelemetry = try container.decodeIfPresent(ArcWatchMonitorTelemetryPayload.self, forKey: .monitorTelemetry)
        historyTail = try container.decode([ArcWatchHistoryTailRow].self, forKey: .historyTail)
        pttPhaseLabel = try container.decode(String.self, forKey: .pttPhaseLabel)
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(WatchHTTPSReadDates.format(emittedAt), forKey: .emittedAt)
        try container.encode(hubID, forKey: .hubID)
        try container.encodeIfPresent(profileID, forKey: .profileID)
        try container.encode(connectionPhase, forKey: .connectionPhase)
        try container.encode(staleAfterSeconds, forKey: .staleAfterSeconds)
        try container.encode(offlineAfterSeconds, forKey: .offlineAfterSeconds)
        try container.encode(channels, forKey: .channels)
        try container.encodeIfPresent(activeSpeaker, forKey: .activeSpeaker)
        try container.encodeIfPresent(monitorTelemetry, forKey: .monitorTelemetry)
        try container.encode(historyTail, forKey: .historyTail)
        try container.encode(pttPhaseLabel, forKey: .pttPhaseLabel)
    }
}

extension WatchHTTPSReadPayload: Codable {}

extension WatchHTTPSReadPayload {
    public func asWatchSnapshot(nowPhoneUnavailable: Bool = true) -> ArcWatchSnapshot {
        ArcWatchSnapshot(
            snapshotEmittedAt: emittedAt,
            profileID: profileID,
            hubID: hubID,
            connectionPhaseSummary: connectionPhase,
            iphoneLink: nowPhoneUnavailable ? .disconnected : .connected,
            sessionCleared: false,
            freshnessPolicy: ArcWatchFreshnessPolicyPayload(
                staleAfterSeconds: staleAfterSeconds,
                offlineAfterSeconds: offlineAfterSeconds
            ),
            monitorTelemetry: monitorTelemetry,
            channels: channels,
            activeSpeaker: activeSpeaker,
            pttPhaseLabel: pttPhaseLabel,
            historyTail: historyTail
        )
    }
}