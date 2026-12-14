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

public struct ArcChannelFixture: Sendable, Equatable, Identifiable {
    public var id: String
    public var name: String
    public var frequencyLabel: String
    public var activity: ArcRadioActivity
    public var isSelected: Bool

    public init(
        id: String,
        name: String,
        frequencyLabel: String,
        activity: ArcRadioActivity,
        isSelected: Bool = false
    ) {
        self.id = id
        self.name = name
        self.frequencyLabel = frequencyLabel
        self.activity = activity
        self.isSelected = isSelected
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