import Foundation
import Observation

/// Bounded diagnostic telemetry and live snapshot for lab clients (#537).
/// Does not participate in TX authorization or lease timing.
@Observable
@MainActor
public final class ArcDiagnosticsCollector {
    public private(set) var snapshot: ArcDiagnosticsSnapshot
    public private(set) var droppedByCapacity: Int = 0
    public var policy: ArcDiagnosticsPolicy

    private var buffer: ArcDiagnosticsTelemetryBuffer
    private var sequence: UInt64 = 0
    private var rttSamples: [Double] = []
    private var sentSignalingCount: Int = 0
    private var droppedSignalingCount: Int = 0
    private var simulatedReceiveDropCount: Int = 0
    private var pendingCorrelatedPingMonotonic: [String: UInt64] = [:]
    static let maxPendingCorrelatedPings = 32
    private var sessionCorrelationID: String?

    public init(policy: ArcDiagnosticsPolicy = .labDefault) {
        self.policy = policy
        self.buffer = ArcDiagnosticsTelemetryBuffer(capacity: policy.eventCapacity)
        self.snapshot = ArcDiagnosticsSnapshot()
    }

    public var events: [ArcDiagnosticsEvent] {
        buffer.events
    }

    public func bindSessionCorrelation(_ correlationID: String?) {
        sessionCorrelationID = correlationID
    }

    public func reset() {
        buffer.removeAll()
        droppedByCapacity = 0
        sequence = 0
        rttSamples = []
        sentSignalingCount = 0
        droppedSignalingCount = 0
        simulatedReceiveDropCount = 0
        pendingCorrelatedPingMonotonic.removeAll()
        snapshot = ArcDiagnosticsSnapshot()
    }

    public func recordPhase(_ phase: ArcConnectionPhase, at: Date, detailCode: String? = nil) {
        append(
            ArcDiagnosticsEvent(
                kind: .sessionPhaseChanged,
                correlationID: sessionCorrelationID,
                emittedAt: at,
                phase: phase,
                detailCode: detailCode,
                sequence: nextSequence()
            )
        )
        if phase == .disconnected {
            markSignalingMeasurementsUnavailable()
            markRtpInboundMeasurementsUnavailable()
            snapshot.reconnect = snapshot.reconnect == .reconnecting ? .failed : .idle
        }
    }

    public func recordReconnectStarted(at: Date) {
        snapshot.reconnect = .reconnecting
        append(
            ArcDiagnosticsEvent(
                kind: .reconnectStarted,
                correlationID: sessionCorrelationID,
                emittedAt: at,
                reconnect: .reconnecting,
                sequence: nextSequence()
            )
        )
    }

    public func recordReconnectFinished(success: Bool, at: Date) {
        snapshot.reconnect = success ? .recovered : .failed
        append(
            ArcDiagnosticsEvent(
                kind: .reconnectFinished,
                correlationID: sessionCorrelationID,
                emittedAt: at,
                reconnect: snapshot.reconnect,
                sequence: nextSequence()
            )
        )
    }

    /// Session lease heartbeat send (observability only; not an RTT ping).
    public func recordHeartbeatSent(at: Date) {
        append(
            ArcDiagnosticsEvent(
                kind: .heartbeatSent,
                correlationID: sessionCorrelationID,
                emittedAt: at,
                sequence: nextSequence()
            )
        )
    }

    public func recordSignalingSend(at: Date, dropped: Bool) {
        if dropped {
            droppedSignalingCount += 1
            snapshot.signalingDropped = droppedSignalingCount
            append(
                ArcDiagnosticsEvent(
                    kind: .signalingDrop,
                    correlationID: sessionCorrelationID,
                    emittedAt: at,
                    detailCode: "send_queue_overflow",
                    sequence: nextSequence()
                )
            )
        } else {
            sentSignalingCount += 1
            append(
                ArcDiagnosticsEvent(
                    kind: .signalingSend,
                    correlationID: sessionCorrelationID,
                    emittedAt: at,
                    sequence: nextSequence()
                )
            )
        }
        recomputeLocalSignalingQueueDropRatio(at: at)
    }

    public func recordSignalingReceive(at: Date) {
        append(
            ArcDiagnosticsEvent(
                kind: .signalingReceive,
                correlationID: sessionCorrelationID,
                emittedAt: at,
                sequence: nextSequence()
            )
        )
    }

    /// Lab transport: simulated loss on the receive path before session delivery.
    public func recordSimulatedSignalingReceiveDrop(at: Date) {
        simulatedReceiveDropCount += 1
        snapshot.simulatedSignalingReceiveDrops = simulatedReceiveDropCount
        snapshot.lastSampleAt = at
        append(
            ArcDiagnosticsEvent(
                kind: .signalingReceiveSimulatedDrop,
                correlationID: sessionCorrelationID,
                emittedAt: at,
                detailCode: "simulated_receive_drop",
                sequence: nextSequence()
            )
        )
    }

    public func recordInboundQueueOverflow(totalDropped: Int, at: Date) {
        snapshot.inboundDropped = totalDropped
        append(
            ArcDiagnosticsEvent(
                kind: .inboundQueueOverflow,
                correlationID: sessionCorrelationID,
                emittedAt: at,
                detailCode: "inbound_count=\(totalDropped)",
                sequence: nextSequence()
            )
        )
    }

    public func recordCorrelatedSignalingPing(
        correlationID: String,
        at: Date,
        monotonic: ArcMonotonicInstant
    ) {
        pendingCorrelatedPingMonotonic[correlationID] = monotonic.nanosecondsSinceBoot
        // Bound unmatched pings (never-answered); drop the oldest by monotonic time.
        while pendingCorrelatedPingMonotonic.count > Self.maxPendingCorrelatedPings {
            guard let oldest = pendingCorrelatedPingMonotonic.min(by: { $0.value < $1.value }) else { break }
            pendingCorrelatedPingMonotonic.removeValue(forKey: oldest.key)
        }
    }

    /// RTT is recorded only when `correlationID` matches a prior ping on the monotonic clock.
    public func recordCorrelatedSignalingPong(
        correlationID: String,
        at: Date,
        monotonic: ArcMonotonicInstant
    ) {
        guard let pingMono = pendingCorrelatedPingMonotonic.removeValue(forKey: correlationID) else {
            return
        }
        let deltaNs = monotonic.nanosecondsSinceBoot &- pingMono
        let sample = ArcMatchedSignalingRoundTripSample(
            correlationID: correlationID,
            rttNanoseconds: deltaNs,
            pongReceivedAt: at
        )
        ingestMatchedSignalingRoundTrip(sample)
    }

    public func ingestMatchedSignalingRoundTrip(_ sample: ArcMatchedSignalingRoundTripSample) {
        ingestMeasuredRoundTrip(
            milliseconds: sample.rttMilliseconds,
            at: sample.pongReceivedAt,
            correlationID: sample.correlationID
        )
    }

    /// Direct RTT ingest (tests or transports that already computed a matched sample).
    public func ingestMeasuredRoundTrip(milliseconds: Double, at: Date, correlationID: String? = nil) {
        pushRTTSample(milliseconds, at: at)
        append(
            ArcDiagnosticsEvent(
                kind: .signalingRoundTrip,
                correlationID: correlationID ?? sessionCorrelationID,
                emittedAt: at,
                rttMilliseconds: milliseconds,
                sequence: nextSequence()
            )
        )
        recomputeSignalingAggregates(at: at)
    }

    /// Future native WebRTC inbound-audio stats; pass nil fields when absent or reset.
    public func ingestRtpInboundMediaDiagnostics(
        packetLossRatio: Double?,
        jitterMilliseconds: Double?,
        sampledAt: Date
    ) {
        applyStaleRtpIfNeeded(now: sampledAt)
        if let packetLossRatio {
            snapshot.rtpInboundPacketLossRatio = ArcMeasuredRatio(measured: packetLossRatio, sampledAt: sampledAt)
        } else {
            snapshot.rtpInboundPacketLossRatio = ArcMeasuredRatio(unavailable: ())
        }
        if let jitterMilliseconds {
            snapshot.rtpInboundJitterMs = ArcMeasuredMilliseconds(measured: jitterMilliseconds, sampledAt: sampledAt)
        } else {
            snapshot.rtpInboundJitterMs = ArcMeasuredMilliseconds(unavailable: ())
        }
    }

    private func pushRTTSample(_ ms: Double, at: Date) {
        rttSamples.append(ms)
        if rttSamples.count > policy.rttSampleWindow {
            rttSamples.removeFirst(rttSamples.count - policy.rttSampleWindow)
        }
        snapshot.lastSampleAt = at
    }

    private func recomputeLocalSignalingQueueDropRatio(at: Date) {
        let total = sentSignalingCount + droppedSignalingCount
        guard total > 0 else {
            snapshot.localSignalingQueueDropRatio = ArcMeasuredRatio(unavailable: ())
            return
        }
        snapshot.localSignalingQueueDropRatio = ArcMeasuredRatio(
            measured: Double(droppedSignalingCount) / Double(total),
            sampledAt: at
        )
        snapshot.lastSampleAt = at
    }

    private func recomputeSignalingAggregates(at: Date) {
        guard !rttSamples.isEmpty else {
            snapshot.signalingLatencyMs = ArcMeasuredMilliseconds(unavailable: ())
            snapshot.signalingJitterMs = ArcMeasuredMilliseconds(unavailable: ())
            return
        }
        let mean = rttSamples.reduce(0, +) / Double(rttSamples.count)
        snapshot.signalingLatencyMs = ArcMeasuredMilliseconds(measured: mean, sampledAt: at)
        if rttSamples.count >= 2 {
            let jitter = rttSamples.map { abs($0 - mean) }.reduce(0, +) / Double(rttSamples.count)
            snapshot.signalingJitterMs = ArcMeasuredMilliseconds(measured: jitter, sampledAt: at)
        } else {
            snapshot.signalingJitterMs = ArcMeasuredMilliseconds(unavailable: ())
        }
        snapshot.lastSampleAt = at
    }

    private func markSignalingMeasurementsUnavailable() {
        snapshot.signalingLatencyMs = ArcMeasuredMilliseconds(unavailable: ())
        snapshot.localSignalingQueueDropRatio = ArcMeasuredRatio(unavailable: ())
        snapshot.signalingJitterMs = ArcMeasuredMilliseconds(unavailable: ())
        rttSamples = []
        pendingCorrelatedPingMonotonic.removeAll()
    }

    private func markRtpInboundMeasurementsUnavailable() {
        snapshot.rtpInboundPacketLossRatio = ArcMeasuredRatio(unavailable: ())
        snapshot.rtpInboundJitterMs = ArcMeasuredMilliseconds(unavailable: ())
    }

    private func applyStaleRtpIfNeeded(now: Date) {
        let stale = policy.staleSampleSeconds
        if let sampled = snapshot.rtpInboundPacketLossRatio.sampledAt,
           now.timeIntervalSince(sampled) > stale
        {
            snapshot.rtpInboundPacketLossRatio = ArcMeasuredRatio(unavailable: ())
        }
        if let sampled = snapshot.rtpInboundJitterMs.sampledAt,
           now.timeIntervalSince(sampled) > stale
        {
            snapshot.rtpInboundJitterMs = ArcMeasuredMilliseconds(unavailable: ())
        }
    }

    private func append(_ event: ArcDiagnosticsEvent) {
        buffer.append(event)
        droppedByCapacity = buffer.droppedByCapacity
    }

    private func nextSequence() -> UInt64 {
        sequence += 1
        return sequence
    }
}