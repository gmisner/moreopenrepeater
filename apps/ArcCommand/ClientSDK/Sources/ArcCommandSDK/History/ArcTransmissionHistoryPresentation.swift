import Foundation

/// UI-agnostic summaries for activity surfaces (#535).
public enum ArcTransmissionHistoryPresentation {
    public struct TimelineItem: Sendable, Equatable, Identifiable {
        public var id: String
        public var channelName: String
        public var summary: String
        public var occurredAt: Date
        public var showsConfirmedTransmit: Bool
        public var showsReceiving: Bool

        public init(
            id: String,
            channelName: String,
            summary: String,
            occurredAt: Date,
            showsConfirmedTransmit: Bool,
            showsReceiving: Bool
        ) {
            self.id = id
            self.channelName = channelName
            self.summary = summary
            self.occurredAt = occurredAt
            self.showsConfirmedTransmit = showsConfirmedTransmit
            self.showsReceiving = showsReceiving
        }
    }

    public struct StripItem: Sendable, Equatable, Identifiable {
        public var id: String
        public var timeLabel: String
        public var kindLabel: String
        public var durationLabel: String
        public var barFill: Double

        public init(id: String, timeLabel: String, kindLabel: String, durationLabel: String, barFill: Double) {
            self.id = id
            self.timeLabel = timeLabel
            self.kindLabel = kindLabel
            self.durationLabel = durationLabel
            self.barFill = barFill
        }
    }

    public static func timelineItems(
        from records: [ArcTransmissionHistoryRecord],
        limit: Int = 24
    ) -> [TimelineItem] {
        Array(records.prefix(limit)).map { record in
            TimelineItem(
                id: record.id,
                channelName: record.channelLabel ?? record.channelID,
                summary: summary(for: record),
                occurredAt: record.endedAt ?? record.startedAt,
                showsConfirmedTransmit: confirmedTransmitChrome(for: record),
                showsReceiving: record.direction == .rx
            )
        }
    }

    public static func stripItems(
        from records: [ArcTransmissionHistoryRecord],
        limit: Int = 12,
        now: Date = Date()
    ) -> [StripItem] {
        let formatter = DateFormatter()
        formatter.timeStyle = .short
        formatter.dateStyle = .none
        return Array(records.prefix(limit)).map { record in
            let duration = record.durationSeconds ?? max(0, now.timeIntervalSince(record.startedAt))
            let fill = min(1.0, max(0.05, duration / 30.0))
            return StripItem(
                id: record.id,
                timeLabel: formatter.string(from: record.startedAt),
                kindLabel: stripKind(for: record),
                durationLabel: formatDuration(duration),
                barFill: fill
            )
        }
    }

    public static func summary(for record: ArcTransmissionHistoryRecord) -> String {
        switch record.direction {
        case .rx:
            if record.endedAt == nil { return "Receiving" }
            return "RX ended"
        case .tx:
            switch record.txState {
            case .confirmed:
                return record.endedAt == nil ? "Transmit confirmed" : "TX released"
            case .requested:
                return "TX requested"
            case .denied:
                return "TX denied"
            case .expired:
                return "TX expired"
            case .revoked:
                return "TX revoked"
            case .released:
                return "TX released"
            case .duplicate:
                return "TX duplicate"
            case .none:
                return "TX"
            }
        }
    }

    public static func confirmedTransmitChrome(for record: ArcTransmissionHistoryRecord) -> Bool {
        record.direction == .tx && record.txState == .confirmed
    }

    private static func stripKind(for record: ArcTransmissionHistoryRecord) -> String {
        switch record.direction {
        case .rx: return "RX"
        case .tx:
            switch record.txState {
            case .confirmed: return "TX OK"
            case .requested: return "TX req"
            case .denied: return "TX deny"
            default: return "TX"
            }
        }
    }

    private static func formatDuration(_ seconds: TimeInterval) -> String {
        if seconds < 10 {
            return String(format: "%.1fs", seconds)
        }
        return String(format: "%.0fs", seconds)
    }
}