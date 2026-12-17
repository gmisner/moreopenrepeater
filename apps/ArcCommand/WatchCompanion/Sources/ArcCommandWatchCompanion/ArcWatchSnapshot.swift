import Foundation

public enum ArcWatchSnapshotConstants {
    public static let schema = "arc.watch.snapshot"
    public static let schemaVersion = 1
    public static let defaultStaleSyncThresholdSeconds: TimeInterval = 30
    public static let defaultHistoryTailCount = 8
}

public enum ArcWatchIPhoneLinkFlag: String, Sendable, Codable, Equatable {
    case connected
    case disconnected
}

public struct ArcWatchFreshnessPolicyPayload: Sendable, Equatable, Codable {
    public var staleAfterSeconds: TimeInterval
    public var offlineAfterSeconds: TimeInterval

    public init(staleAfterSeconds: TimeInterval, offlineAfterSeconds: TimeInterval) {
        self.staleAfterSeconds = staleAfterSeconds
        self.offlineAfterSeconds = offlineAfterSeconds
    }
}

public struct ArcWatchChannelRow: Sendable, Equatable, Codable, Identifiable {
    public var id: String { channelID }
    public var channelID: String
    public var label: String
    public var state: String
    public var lastSeenAgeSeconds: TimeInterval?

    public init(
        channelID: String,
        label: String,
        state: String,
        lastSeenAgeSeconds: TimeInterval? = nil
    ) {
        self.channelID = channelID
        self.label = label
        self.state = state
        self.lastSeenAgeSeconds = lastSeenAgeSeconds
    }
}

public struct ArcWatchActiveSpeakerPayload: Sendable, Equatable, Codable {
    public var channelID: String
    public var speakerRef: String
    public var displayLabel: String?

    public init(channelID: String, speakerRef: String, displayLabel: String? = nil) {
        self.channelID = channelID
        self.speakerRef = speakerRef
        self.displayLabel = displayLabel
    }
}

public struct ArcWatchMonitorTelemetryPayload: Sendable, Equatable, Codable {
    public var modeLabel: String
    public var focusChannelID: String?
    public var admittedMonitorCount: Int
    public var lastRefusalCode: String?

    public init(
        modeLabel: String,
        focusChannelID: String?,
        admittedMonitorCount: Int,
        lastRefusalCode: String? = nil
    ) {
        self.modeLabel = modeLabel
        self.focusChannelID = focusChannelID
        self.admittedMonitorCount = admittedMonitorCount
        self.lastRefusalCode = lastRefusalCode
    }
}

public struct ArcWatchHistoryTailRow: Sendable, Equatable, Codable, Identifiable {
    public var id: String
    public var direction: String
    public var channelID: String
    public var channelLabel: String?
    public var speakerRef: String?
    public var startedAt: Date
    public var txState: String?

    public init(
        id: String,
        direction: String,
        channelID: String,
        channelLabel: String? = nil,
        speakerRef: String? = nil,
        startedAt: Date,
        txState: String? = nil
    ) {
        self.id = id
        self.direction = direction
        self.channelID = channelID
        self.channelLabel = channelLabel
        self.speakerRef = speakerRef
        self.startedAt = startedAt
        self.txState = txState
    }
}

/// Redacted companion snapshot for WatchConnectivity `applicationContext` (#539).
public struct ArcWatchSnapshot: Sendable, Equatable {
    public var schema: String
    public var version: Int
    public var snapshotEmittedAt: Date
    public var profileID: String?
    public var hubID: String?
    public var connectionPhaseSummary: String
    public var iphoneLink: ArcWatchIPhoneLinkFlag
    public var sessionCleared: Bool
    public var freshnessPolicy: ArcWatchFreshnessPolicyPayload
    public var txDestinationChannelID: String?
    public var txDestinationLabel: String?
    public var monitorTelemetry: ArcWatchMonitorTelemetryPayload?
    public var channels: [ArcWatchChannelRow]
    public var activeSpeaker: ArcWatchActiveSpeakerPayload?
    public var pttPhaseLabel: String
    public var historyTail: [ArcWatchHistoryTailRow]

    public init(
        schema: String = ArcWatchSnapshotConstants.schema,
        version: Int = ArcWatchSnapshotConstants.schemaVersion,
        snapshotEmittedAt: Date,
        profileID: String? = nil,
        hubID: String? = nil,
        connectionPhaseSummary: String,
        iphoneLink: ArcWatchIPhoneLinkFlag,
        sessionCleared: Bool = false,
        freshnessPolicy: ArcWatchFreshnessPolicyPayload,
        txDestinationChannelID: String? = nil,
        txDestinationLabel: String? = nil,
        monitorTelemetry: ArcWatchMonitorTelemetryPayload? = nil,
        channels: [ArcWatchChannelRow] = [],
        activeSpeaker: ArcWatchActiveSpeakerPayload? = nil,
        pttPhaseLabel: String = "idle",
        historyTail: [ArcWatchHistoryTailRow] = []
    ) {
        self.schema = schema
        self.version = version
        self.snapshotEmittedAt = snapshotEmittedAt
        self.profileID = profileID
        self.hubID = hubID
        self.connectionPhaseSummary = connectionPhaseSummary
        self.iphoneLink = iphoneLink
        self.sessionCleared = sessionCleared
        self.freshnessPolicy = freshnessPolicy
        self.txDestinationChannelID = txDestinationChannelID
        self.txDestinationLabel = txDestinationLabel
        self.monitorTelemetry = monitorTelemetry
        self.channels = channels
        self.activeSpeaker = activeSpeaker
        self.pttPhaseLabel = pttPhaseLabel
        self.historyTail = historyTail
    }
}