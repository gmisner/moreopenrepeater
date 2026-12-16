import Foundation
import Observation

/// Bounded diagnostic telemetry and live snapshot for lab clients (#537).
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
    private var receivedSignalingCount: Int = 0
    private var droppedSignalingCount: Int = 0
    private var pendingHeartbeatSentAt: Date?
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
        receivedSignalingCount = 0
        droppedSignalingCount = 0
        pendingHeartbeatSentAt = nil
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
            snapshot.signalingLatencyMs = ArcMeasuredMilliseconds(unavailable: ())
            snapshot.packetLoss = ArcMeasuredRatio(unavailable: ())
            snapshot.jitterMs = ArcMeasuredMilliseconds(unavailable: ())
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

    public func recordHeartbeatSent(at: Date) {
        pendingHeartbeatSentAt = at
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
        recomputeLoss(at: at)
    }

    public func recordSignalingReceive(at: Date) {
        receivedSignalingCount += 1
        append(
            ArcDiagnosticsEvent(
                kind: .signalingReceive,
                correlationID: sessionCorrelationID,
                emittedAt: at,
                sequence: nextSequence()
            )
        )
        recomputeLoss(at: at)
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

    /// Lab/measured RTT sample (from mock transport instrumentation or hub clock).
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
        recomputeAggregates(at: at)
    }

    public func completeHeartbeatRoundTrip(at: Date) {
        guard let sent = pendingHeartbeatSentAt else { return }
        pendingHeartbeatSentAt = nil
        let ms = max(0, at.timeIntervalSince(sent) * 1000)
        ingestMeasuredRoundTrip(milliseconds: ms, at: at)
    }

    private func pushRTTSample(_ ms: Double, at: Date) {
        rttSamples.append(ms)
        if rttSamples.count > policy.rttSampleWindow {
            rttSamples.removeFirst(rttSamples.count - policy.rttSampleWindow)
        }
        snapshot.lastSampleAt = at
    }

    private func recomputeLoss(at: Date) {
        let total = sentSignalingCount + droppedSignalingCount
        guard total > 0 else {
            snapshot.packetLoss = ArcMeasuredRatio(unavailable: ())
            return
        }
        snapshot.packetLoss = ArcMeasuredRatio(measured: Double(droppedSignalingCount) / Double(total))
        snapshot.lastSampleAt = at
    }

    private func recomputeAggregates(at: Date) {
        guard !rttSamples.isEmpty else {
            snapshot.signalingLatencyMs = ArcMeasuredMilliseconds(unavailable: ())
            snapshot.jitterMs = ArcMeasuredMilliseconds(unavailable: ())
            return
        }
        let mean = rttSamples.reduce(0, +) / Double(rttSamples.count)
        snapshot.signalingLatencyMs = ArcMeasuredMilliseconds(measured: mean)
        if rttSamples.count >= 2 {
            let jitter = rttSamples.map { abs($0 - mean) }.reduce(0, +) / Double(rttSamples.count)
            snapshot.jitterMs = ArcMeasuredMilliseconds(measured: jitter)
        } else {
            snapshot.jitterMs = ArcMeasuredMilliseconds(unavailable: ())
        }
        snapshot.lastSampleAt = at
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