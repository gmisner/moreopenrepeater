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
        public var packetLoss: ArcMeasuredRatio
        public var jitterMs: ArcMeasuredMilliseconds

        public init(
            band: QualityBand,
            statusLabel: String,
            detailLabel: String,
            reconnectLabel: String,
            latencyMs: ArcMeasuredMilliseconds,
            packetLoss: ArcMeasuredRatio,
            jitterMs: ArcMeasuredMilliseconds
        ) {
            self.band = band
            self.statusLabel = statusLabel
            self.detailLabel = detailLabel
            self.reconnectLabel = reconnectLabel
            self.latencyMs = latencyMs
            self.packetLoss = packetLoss
            self.jitterMs = jitterMs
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
        var detail = detailMetrics(diagnostics)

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

        if diagnostics.packetLoss.availability == .measured,
           let loss = diagnostics.packetLoss.value,
           loss >= 0.08
        {
            band = .impaired
            status = "High packet loss"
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
            packetLoss: diagnostics.packetLoss,
            jitterMs: diagnostics.jitterMs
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

    private static func detailMetrics(_ diagnostics: ArcDiagnosticsSnapshot) -> String {
        var parts: [String] = []
        if let ms = diagnostics.signalingLatencyMs.roundedMilliseconds {
            parts.append("Latency \(ms) ms")
        } else {
            parts.append("Latency unavailable")
        }
        if let loss = diagnostics.packetLoss.percentLabel {
            parts.append("Loss \(loss)")
        } else {
            parts.append("Loss unavailable")
        }
        if let jitter = diagnostics.jitterMs.roundedMilliseconds {
            parts.append("Jitter \(jitter) ms")
        } else {
            parts.append("Jitter unavailable")
        }
        if diagnostics.inboundDropped > 0 {
            parts.append("Inbound drops \(diagnostics.inboundDropped)")
        }
        if diagnostics.signalingDropped > 0 {
            parts.append("Signaling drops \(diagnostics.signalingDropped)")
        }
        return parts.joined(separator: " · ")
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