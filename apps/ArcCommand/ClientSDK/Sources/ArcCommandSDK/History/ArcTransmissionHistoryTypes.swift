import Foundation

/// RX vs operator TX metadata sessions (#535). No audio or message payload fields.
public enum ArcTransmissionDirection: String, Sendable, Codable, CaseIterable {
    case rx
    case tx
}

/// Wire-adjacent TX lifecycle; **confirmed** only when the hub granted an active TX lease.
public enum ArcTxLifecycleState: String, Sendable, Codable, CaseIterable {
    case requested
    case denied
    case expired
    case revoked
    case confirmed
    case released
    case duplicate
}

/// One bounded history row (completed or in-progress session metadata).
public struct ArcTransmissionHistoryRecord: Sendable, Equatable, Identifiable {
    public var id: String
    public var eventMessageID: String
    public var sequence: Int
    public var bootID: String
    public var direction: ArcTransmissionDirection
    public var channelID: String
    public var channelLabel: String?
    public var speakerRef: String?
    public var callsign: String?
    public var displayName: String?
    public var startedAt: Date
    public var endedAt: Date?
    public var txState: ArcTxLifecycleState?
    public var denialCode: String?
    public var correlationID: String?

    public var isConfirmedTransmit: Bool {
        direction == .tx && txState == .confirmed && endedAt == nil
    }

    public var durationSeconds: TimeInterval? {
        guard let endedAt else { return nil }
        return max(0, endedAt.timeIntervalSince(startedAt))
    }

    public init(
        id: String,
        eventMessageID: String,
        sequence: Int,
        bootID: String,
        direction: ArcTransmissionDirection,
        channelID: String,
        channelLabel: String? = nil,
        speakerRef: String? = nil,
        callsign: String? = nil,
        displayName: String? = nil,
        startedAt: Date,
        endedAt: Date? = nil,
        txState: ArcTxLifecycleState? = nil,
        denialCode: String? = nil,
        correlationID: String? = nil
    ) {
        self.id = id
        self.eventMessageID = eventMessageID
        self.sequence = sequence
        self.bootID = bootID
        self.direction = direction
        self.channelID = channelID
        self.channelLabel = channelLabel
        self.speakerRef = speakerRef
        self.callsign = callsign
        self.displayName = displayName
        self.startedAt = startedAt
        self.endedAt = endedAt
        self.txState = txState
        self.denialCode = denialCode
        self.correlationID = correlationID
    }
}

public struct ArcTransmissionHistoryPolicy: Sendable, Equatable {
    public var maxRecordCount: Int
    public var maxAgeSeconds: TimeInterval
    /// Max unmatched `tx.request` rows held for `tx.decision` correlation (#560).
    public var maxPendingTxRequestCount: Int
    /// Drop pending TX requests older than this (by request `emittedAt`) vs injected `now` (#560).
    public var maxPendingTxRequestAgeSeconds: TimeInterval

    public init(
        maxRecordCount: Int = 256,
        maxAgeSeconds: TimeInterval = 86_400,
        maxPendingTxRequestCount: Int = 64,
        maxPendingTxRequestAgeSeconds: TimeInterval = 600
    ) {
        self.maxRecordCount = max(1, maxRecordCount)
        self.maxAgeSeconds = max(1, maxAgeSeconds)
        self.maxPendingTxRequestCount = max(1, maxPendingTxRequestCount)
        self.maxPendingTxRequestAgeSeconds = max(1, maxPendingTxRequestAgeSeconds)
    }

    public static let labDefault = ArcTransmissionHistoryPolicy()
}

public struct ArcTransmissionHistoryFilter: Sendable, Equatable {
    public var channelIDs: Set<String>?
    public var directions: Set<ArcTransmissionDirection>?
    public var speakerRef: String?
    public var startedAfter: Date?
    public var startedBefore: Date?

    public init(
        channelIDs: Set<String>? = nil,
        directions: Set<ArcTransmissionDirection>? = nil,
        speakerRef: String? = nil,
        startedAfter: Date? = nil,
        startedBefore: Date? = nil
    ) {
        self.channelIDs = channelIDs
        self.directions = directions
        self.speakerRef = speakerRef
        self.startedAfter = startedAfter
        self.startedBefore = startedBefore
    }
}

/// Privacy surface for tests — history rows must never carry content or credential fields.
public enum ArcTransmissionHistoryPrivacy {
    public static let forbiddenMetadataKeys: Set<String> = [
        "audio",
        "transcript",
        "transcription",
        "message_body",
        "lease_token",
        "wire_nonce",
        "grant_token",
        "access_token",
        "refresh_token",
        "idempotency_key",
    ]
}