import Foundation

public enum ArcDiagnosticsEventKind: String, Codable, Sendable, Equatable {
    case sessionPhaseChanged = "session.phase_changed"
    case signalingRoundTrip = "signaling.rtt_sample"
    case signalingSend = "signaling.send"
    case signalingReceive = "signaling.receive"
    case signalingDrop = "signaling.drop"
    case signalingReceiveSimulatedDrop = "signaling.receive_simulated_drop"
    case inboundQueueOverflow = "session.inbound_overflow"
    case reconnectStarted = "reconnect.started"
    case reconnectFinished = "reconnect.finished"
    case heartbeatSent = "session.heartbeat_sent"
}

public enum ArcReconnectPresentation: String, Codable, Sendable, Equatable {
    case idle
    case reconnecting
    case recovered
    case failed
}

/// Versioned structured diagnostic event (#537). No audio or message payloads.
public struct ArcDiagnosticsEvent: Codable, Sendable, Equatable, Identifiable {
    public static let schemaVersion = 1

    public var id: String
    public var schemaVersion: Int
    public var kind: ArcDiagnosticsEventKind
    public var correlationID: String?
    public var emittedAt: Date
    public var phase: ArcConnectionPhase?
    public var rttMilliseconds: Double?
    public var lossRatio: Double?
    public var jitterMilliseconds: Double?
    public var reconnect: ArcReconnectPresentation?
    public var detailCode: String?
    public var sequence: UInt64

    public init(
        id: String = UUID().uuidString,
        schemaVersion: Int = ArcDiagnosticsEvent.schemaVersion,
        kind: ArcDiagnosticsEventKind,
        correlationID: String? = nil,
        emittedAt: Date,
        phase: ArcConnectionPhase? = nil,
        rttMilliseconds: Double? = nil,
        lossRatio: Double? = nil,
        jitterMilliseconds: Double? = nil,
        reconnect: ArcReconnectPresentation? = nil,
        detailCode: String? = nil,
        sequence: UInt64
    ) {
        self.id = id
        self.schemaVersion = schemaVersion
        self.kind = kind
        self.correlationID = correlationID
        self.emittedAt = emittedAt
        self.phase = phase
        self.rttMilliseconds = rttMilliseconds
        self.lossRatio = lossRatio
        self.jitterMilliseconds = jitterMilliseconds
        self.reconnect = reconnect
        self.detailCode = detailCode
        self.sequence = sequence
    }
}

public struct ArcDiagnosticsSnapshot: Equatable, Sendable, Codable {
    public var signalingLatencyMs: ArcMeasuredMilliseconds
    /// Lab: fraction of outbound signaling frames dropped by the local send queue (not RF or RTP loss).
    public var localSignalingQueueDropRatio: ArcMeasuredRatio
    /// Signaling RTT jitter derived from matched round-trip samples only.
    public var signalingJitterMs: ArcMeasuredMilliseconds
    /// Native WebRTC inbound-audio stats feed (#562); no wire fabrication.
    public var rtpInboundPacketLossRatio: ArcMeasuredRatio
    public var rtpInboundJitterMs: ArcMeasuredMilliseconds
    public var reconnect: ArcReconnectPresentation
    public var inboundDropped: Int
    /// Count of local send-queue drops (numerator for `localSignalingQueueDropRatio`).
    public var signalingDropped: Int
    /// Lab simulator: receive path drops before delivery to session (separate from send-queue drops).
    public var simulatedSignalingReceiveDrops: Int
    public var lastSampleAt: Date?

    enum CodingKeys: String, CodingKey {
        case signalingLatencyMs
        case localSignalingQueueDropRatio = "local_signaling_queue_drop_ratio"
        case signalingJitterMs
        case rtpInboundPacketLossRatio = "rtp_inbound_packet_loss_ratio"
        case rtpInboundJitterMs = "rtp_inbound_jitter_ms"
        case reconnect
        case inboundDropped
        case signalingDropped
        case simulatedSignalingReceiveDrops = "simulated_signaling_receive_drops"
        case lastSampleAt
    }

    public init(
        signalingLatencyMs: ArcMeasuredMilliseconds = ArcMeasuredMilliseconds(unavailable: ()),
        localSignalingQueueDropRatio: ArcMeasuredRatio = ArcMeasuredRatio(unavailable: ()),
        signalingJitterMs: ArcMeasuredMilliseconds = ArcMeasuredMilliseconds(unavailable: ()),
        rtpInboundPacketLossRatio: ArcMeasuredRatio = ArcMeasuredRatio(unavailable: ()),
        rtpInboundJitterMs: ArcMeasuredMilliseconds = ArcMeasuredMilliseconds(unavailable: ()),
        reconnect: ArcReconnectPresentation = .idle,
        inboundDropped: Int = 0,
        signalingDropped: Int = 0,
        simulatedSignalingReceiveDrops: Int = 0,
        lastSampleAt: Date? = nil
    ) {
        self.signalingLatencyMs = signalingLatencyMs
        self.localSignalingQueueDropRatio = localSignalingQueueDropRatio
        self.signalingJitterMs = signalingJitterMs
        self.rtpInboundPacketLossRatio = rtpInboundPacketLossRatio
        self.rtpInboundJitterMs = rtpInboundJitterMs
        self.reconnect = reconnect
        self.inboundDropped = inboundDropped
        self.signalingDropped = signalingDropped
        self.simulatedSignalingReceiveDrops = simulatedSignalingReceiveDrops
        self.lastSampleAt = lastSampleAt
    }
}

public struct ArcDiagnosticsPolicy: Sendable, Equatable {
    public var eventCapacity: Int
    public var rttSampleWindow: Int
    public var staleSampleSeconds: TimeInterval

    public init(
        eventCapacity: Int = 256,
        rttSampleWindow: Int = 32,
        staleSampleSeconds: TimeInterval = 120
    ) {
        self.eventCapacity = max(8, eventCapacity)
        self.rttSampleWindow = max(4, rttSampleWindow)
        self.staleSampleSeconds = staleSampleSeconds
    }

    public static let labDefault = ArcDiagnosticsPolicy()
}