import Foundation

/// Live RF activity for UI fixtures only — not wired to hardware (#526).
public enum ArcRadioActivity: String, Sendable, CaseIterable {
    case idle
    case receiving
    case transmittingConfirmed

    public var accessibilityLabel: String {
        switch self {
        case .idle: "Idle"
        case .receiving: "Receiving"
        case .transmittingConfirmed: "Transmitting, confirmed"
        }
    }

    public var shortLabel: String {
        switch self {
        case .idle: "Idle"
        case .receiving: "RX"
        case .transmittingConfirmed: "TX"
        }
    }
}

/// PTT UI state machine for previews. Grant acknowledgment is simulated in fixtures.
public enum ArcPTTPhase: String, Sendable, CaseIterable {
    case idle
    case request
    case granted
    case denied
    case releasing
    case offline
    case stale

    public var accessibilityLabel: String {
        switch self {
        case .idle: "Push to talk idle"
        case .request: "Requesting transmit"
        case .granted: "Transmit granted"
        case .denied: "Transmit denied"
        case .releasing: "Releasing transmit"
        case .offline: "Offline"
        case .stale: "Stale connection"
        }
    }

    public var operatorLabel: String {
        switch self {
        case .idle: "Hold to talk"
        case .request: "Requesting…"
        case .granted: "On the air"
        case .denied: "Denied"
        case .releasing: "Releasing…"
        case .offline: "Hub offline"
        case .stale: "Stale hub link"
        }
    }
}

public enum ArcNetworkHealth: String, Sendable, CaseIterable {
    case healthy
    case degraded
    case offline

    public var label: String {
        switch self {
        case .healthy: "Hub OK"
        case .degraded: "Hub slow"
        case .offline: "Hub offline"
        }
    }

    public var accessibilityLabel: String {
        switch self {
        case .healthy: "Hub connection healthy"
        case .degraded: "Hub connection degraded"
        case .offline: "Hub connection offline"
        }
    }
}

public enum ArcScanState: String, Sendable, CaseIterable {
    case stopped
    case scanning
    case paused

    public var label: String {
        switch self {
        case .stopped: "Scan off"
        case .scanning: "Scanning"
        case .paused: "Scan paused"
        }
    }
}

/// Directory / hub freshness for channel tiles (distinct from on-air activity).
public enum ArcChannelAvailability: String, Sendable, CaseIterable {
    case online
    case stale
    case offline
    case unavailable

    public var label: String {
        switch self {
        case .online: "Available"
        case .stale: "Stale"
        case .offline: "Offline"
        case .unavailable: "Unavailable"
        }
    }

    public var accessibilityLabel: String {
        switch self {
        case .online: "Channel available"
        case .stale: "Channel data stale"
        case .offline: "Channel offline"
        case .unavailable: "Channel unavailable"
        }
    }
}

public struct ArcChannelFixture: Sendable, Equatable, Identifiable {
    public var id: String
    public var name: String
    public var frequencyLabel: String
    public var activity: ArcRadioActivity
    public var availability: ArcChannelAvailability
    public var isMonitoring: Bool
    public var isTransmitDestination: Bool
    public var isSelected: Bool

    public init(
        id: String,
        name: String,
        frequencyLabel: String,
        activity: ArcRadioActivity,
        availability: ArcChannelAvailability = .online,
        isMonitoring: Bool = false,
        isTransmitDestination: Bool = false,
        isSelected: Bool = false
    ) {
        self.id = id
        self.name = name
        self.frequencyLabel = frequencyLabel
        self.activity = activity
        self.availability = availability
        self.isMonitoring = isMonitoring
        self.isTransmitDestination = isTransmitDestination
        self.isSelected = isSelected
    }
}

public struct ArcActivityTimelineEntry: Sendable, Equatable, Identifiable {
    public var id: String
    public var channelName: String
    public var summary: String
    public var occurredAt: Date
    public var activity: ArcRadioActivity

    public init(
        id: String,
        channelName: String,
        summary: String,
        occurredAt: Date,
        activity: ArcRadioActivity
    ) {
        self.id = id
        self.channelName = channelName
        self.summary = summary
        self.occurredAt = occurredAt
        self.activity = activity
    }
}

public struct ArcSpeakerFixture: Sendable, Equatable {
    public var callsign: String
    public var displayName: String?
    public var isLocal: Bool

    public init(callsign: String, displayName: String? = nil, isLocal: Bool = false) {
        self.callsign = callsign
        self.displayName = displayName
        self.isLocal = isLocal
    }
}