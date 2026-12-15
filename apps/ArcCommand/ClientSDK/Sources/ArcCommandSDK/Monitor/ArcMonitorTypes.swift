import Foundation

public enum ArcMonitorMode: Sendable, Equatable {
    case idle
    case singleChannel(String)
    case traditionalScan(ScanPlan)
    case priorityScan(ScanPlan, priorityChannelIDs: Set<String>)
    case visualOnly(Set<String>)
}

public struct ScanPlan: Sendable, Equatable {
    public var channelOrder: [String]
    public var dwellSeconds: TimeInterval
    public var hangSeconds: TimeInterval

    public init(channelOrder: [String], dwellSeconds: TimeInterval = 2, hangSeconds: TimeInterval = 3) {
        self.channelOrder = channelOrder
        self.dwellSeconds = dwellSeconds
        self.hangSeconds = hangSeconds
    }
}

public struct ChannelMonitorGain: Sendable, Hashable {
    public var volume: Float
    public var isMuted: Bool

    public init(volume: Float = 1, isMuted: Bool = false) {
        self.volume = min(1, max(0, volume))
        self.isMuted = isMuted
    }
}

public enum MonitorRefusalReason: String, Sendable, Equatable {
    case concurrentLimit = "monitor.concurrent_limit"
    case singleStreamOnly = "monitor.single_stream_only"
    case unknownChannel = "monitor.unknown_channel"
    case notMultiMonitorCapable = "monitor.not_capable"
}

public struct MonitorAdmissionEvent: Sendable, Equatable {
    public var channelID: String
    public var admitted: Bool
    public var reason: MonitorRefusalReason?

    public init(channelID: String, admitted: Bool, reason: MonitorRefusalReason? = nil) {
        self.channelID = channelID
        self.admitted = admitted
        self.reason = reason
    }
}

public enum MonitorAudioLayout: Sendable, Equatable {
    case silent
    case single(String)
    case mixed([String])
    case stereo(left: String, right: String)
}

public struct MonitorSpeakerActivity: Sendable, Equatable {
    public var channelID: String
    public var speakerRef: String
    public var startedAtMonotonic: TimeInterval

    public init(channelID: String, speakerRef: String, startedAtMonotonic: TimeInterval) {
        self.channelID = channelID
        self.speakerRef = speakerRef
        self.startedAtMonotonic = startedAtMonotonic
    }
}

public struct MonitorScanTelemetry: Sendable, Equatable {
    public var modeLabel: String
    public var focusChannelID: String?
    public var audioLayout: MonitorAudioLayout
    public var admittedMonitorCount: Int
    public var lastRefusal: MonitorAdmissionEvent?

    public init(
        modeLabel: String,
        focusChannelID: String?,
        audioLayout: MonitorAudioLayout,
        admittedMonitorCount: Int,
        lastRefusal: MonitorAdmissionEvent? = nil
    ) {
        self.modeLabel = modeLabel
        self.focusChannelID = focusChannelID
        self.audioLayout = audioLayout
        self.admittedMonitorCount = admittedMonitorCount
        self.lastRefusal = lastRefusal
    }
}