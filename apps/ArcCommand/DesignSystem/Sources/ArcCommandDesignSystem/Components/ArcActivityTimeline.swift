import SwiftUI

/// Horizontal recent-activity strip for dispatch consoles (fixture / lab data).
public struct ArcActivityTimeline: View {
    @Environment(\.arcPalette) private var palette

    public let entries: [ArcActivityTimelineEntry]

    public init(entries: [ArcActivityTimelineEntry]) {
        self.entries = entries
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Recent activity")
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(palette.textPrimary)
                .accessibilityAddTraits(.isHeader)

            if entries.isEmpty {
                Text("No recent events")
                    .font(.caption)
                    .foregroundStyle(palette.textSecondary)
                    .frame(maxWidth: .infinity, minHeight: ArcMetrics.minTouchTarget, alignment: .leading)
            } else {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 10) {
                        ForEach(entries) { entry in
                            timelineCell(entry)
                        }
                    }
                    .padding(.vertical, 4)
                }
            }
        }
    }

    private func timelineCell(_ entry: ArcActivityTimelineEntry) -> some View {
        let tint = tint(for: entry.activity)
        return VStack(alignment: .leading, spacing: 6) {
            Text(timeLabel(entry.occurredAt))
                .font(.caption2.monospacedDigit())
                .foregroundStyle(palette.textSecondary)
            RoundedRectangle(cornerRadius: 3)
                .fill(tint)
                .frame(width: 4, height: 36)
            Text(entry.channelName)
                .font(.caption.weight(.semibold))
                .foregroundStyle(palette.textPrimary)
                .lineLimit(1)
            Text(entry.summary)
                .font(.caption2)
                .foregroundStyle(tint)
                .lineLimit(2)
        }
        .frame(width: 120, alignment: .leading)
        .padding(10)
        .background(palette.surfaceElevated)
        .overlay(
            RoundedRectangle(cornerRadius: ArcMetrics.chipCornerRadius)
                .stroke(palette.border, lineWidth: 1)
        )
        .clipShape(RoundedRectangle(cornerRadius: ArcMetrics.chipCornerRadius))
        .accessibilityElement(children: .combine)
        .accessibilityLabel(
            "\(entry.channelName), \(entry.summary), \(entry.activity.accessibilityLabel), \(timeLabel(entry.occurredAt))"
        )
    }

    private func tint(for activity: ArcRadioActivity) -> Color {
        switch activity {
        case .idle: palette.idle
        case .receiving: palette.rx
        case .transmittingConfirmed: palette.txConfirmed
        }
    }

    private func timeLabel(_ date: Date) -> String {
        let formatter = DateFormatter()
        formatter.timeStyle = .short
        formatter.dateStyle = .none
        return formatter.string(from: date)
    }
}