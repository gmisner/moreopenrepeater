import Foundation

/// UI-agnostic connection quality model with text labels (not color-only) (#537).
public enum ArcConnectionQualityPresentation {
    public enum QualityBand: String, Sendable, Equatable {
        case good
        case impaired
        case offline
        case unknown
    }

    public struct Summary: Equatable, Sendable {
        public var band: QualityBand
        public var statusLabel: String
        public var detailLabel: String
        public var reconnectLabel: String
        public var latencyMs: ArcMeasuredMilliseconds
        public var localSignalingQueueDropRatio: ArcMeasuredRatio
        public var signalingJitterMs: ArcMeasuredMilliseconds

        public init(
            band: QualityBand,
            statusLabel: String,
            detailLabel: String,
            reconnectLabel: String,
            latencyMs: ArcMeasuredMilliseconds,
            localSignalingQueueDropRatio: ArcMeasuredRatio,
            signalingJitterMs: ArcMeasuredMilliseconds
        ) {
            self.band = band
            self.statusLabel = statusLabel
            self.detailLabel = detailLabel
            self.reconnectLabel = reconnectLabel
            self.latencyMs = latencyMs
            self.localSignalingQueueDropRatio = localSignalingQueueDropRatio
            self.signalingJitterMs = signalingJitterMs
        }
    }

    public static func summarize(
        sessionPhase: ArcConnectionPhase,
        diagnostics: ArcDiagnosticsSnapshot,
        hubStale: Bool = false,
        now: Date,
        staleAfterSeconds: TimeInterval = ArcDiagnosticsPolicy.labDefault.staleSampleSeconds
    ) -> Summary {
        let reconnectLabel = reconnectText(diagnostics.reconnect)
        var band = bandForPhase(sessionPhase, hubStale: hubStale)
        var status = statusLabel(band: band)
        var detail = detailMetrics(diagnostics, now: now, staleAfterSeconds: staleAfterSeconds)

        if diagnostics.reconnect == .reconnecting {
            band = .impaired
            status = "Reconnecting to hub"
        } else if let last = diagnostics.lastSampleAt,
                  now.timeIntervalSince(last) > staleAfterSeconds,
                  sessionPhase == .active
        {
            band = .impaired
            status = "Measurements stale"
            detail = "Last sample \(Int(now.timeIntervalSince(last)))s ago. \(detail)"
        }

        if diagnostics.localSignalingQueueDropRatio.availability == .measured,
           let loss = diagnostics.localSignalingQueueDropRatio.value,
           loss >= 0.08
        {
            band = .impaired
            status = "High local signaling queue drops"
        }

        if diagnostics.signalingLatencyMs.availability == .measured,
           let ms = diagnostics.signalingLatencyMs.value,
           ms >= 350
        {
            band = .impaired
            status = "High signaling latency"
        }

        return Summary(
            band: band,
            statusLabel: status,
            detailLabel: detail,
            reconnectLabel: reconnectLabel,
            latencyMs: diagnostics.signalingLatencyMs,
            localSignalingQueueDropRatio: diagnostics.localSignalingQueueDropRatio,
            signalingJitterMs: diagnostics.signalingJitterMs
        )
    }

    private static func bandForPhase(_ phase: ArcConnectionPhase, hubStale: Bool) -> QualityBand {
        if hubStale { return .impaired }
        switch phase {
        case .active: return .good
        case .disconnected, .failed, .unsupportedProtocol: return .offline
        case .discovering, .authenticating, .connectingSignaling, .awaitingWelcome:
            return .impaired
        }
    }

    private static func statusLabel(band: QualityBand) -> String {
        switch band {
        case .good: "Hub link OK"
        case .impaired: "Hub link impaired"
        case .offline: "Hub offline"
        case .unknown: "Hub link unknown"
        }
    }

    private static func detailMetrics(
        _ diagnostics: ArcDiagnosticsSnapshot,
        now: Date,
        staleAfterSeconds: TimeInterval
    ) -> String {
        var parts: [String] = []
        if let ms = diagnostics.signalingLatencyMs.roundedMilliseconds {
            parts.append("Latency \(ms) ms")
        } else {
            parts.append("Latency unavailable")
        }
        if let loss = diagnostics.localSignalingQueueDropRatio.percentLabel {
            parts.append("Local signaling queue drops \(loss)")
        } else {
            parts.append("Local signaling queue drops unavailable")
        }
        if let jitter = diagnostics.signalingJitterMs.roundedMilliseconds {
            parts.append("Signaling jitter \(jitter) ms")
        } else {
            parts.append("Signaling jitter unavailable")
        }
        if let rtpLoss = freshPercentLabel(diagnostics.rtpInboundPacketLossRatio, now: now, staleAfterSeconds: staleAfterSeconds) {
            parts.append("RTP inbound loss \(rtpLoss)")
        }
        if let rtpJitter = freshMillisecondsLabel(diagnostics.rtpInboundJitterMs, now: now, staleAfterSeconds: staleAfterSeconds) {
            parts.append("RTP inbound jitter \(rtpJitter) ms")
        }
        if diagnostics.inboundDropped > 0 {
            parts.append("Inbound drops \(diagnostics.inboundDropped)")
        }
        if diagnostics.signalingDropped > 0 {
            parts.append("Signaling queue drops \(diagnostics.signalingDropped)")
        }
        if diagnostics.simulatedSignalingReceiveDrops > 0 {
            parts.append("Simulated receive drops \(diagnostics.simulatedSignalingReceiveDrops)")
        }
        return parts.joined(separator: " · ")
    }

    private static func freshPercentLabel(
        _ metric: ArcMeasuredRatio,
        now: Date,
        staleAfterSeconds: TimeInterval
    ) -> String? {
        guard metric.availability == .measured, let sampled = metric.sampledAt else { return nil }
        guard now.timeIntervalSince(sampled) <= staleAfterSeconds else { return nil }
        return metric.percentLabel
    }

    private static func freshMillisecondsLabel(
        _ metric: ArcMeasuredMilliseconds,
        now: Date,
        staleAfterSeconds: TimeInterval
    ) -> Int? {
        guard metric.availability == .measured, let sampled = metric.sampledAt else { return nil }
        guard now.timeIntervalSince(sampled) <= staleAfterSeconds else { return nil }
        return metric.roundedMilliseconds
    }

    private static func reconnectText(_ reconnect: ArcReconnectPresentation) -> String {
        switch reconnect {
        case .idle: "Reconnect idle"
        case .reconnecting: "Reconnect in progress"
        case .recovered: "Reconnect recovered"
        case .failed: "Reconnect failed"
        }
    }
}