import ArcCommandDesignSystem
import SwiftUI

/// Horizontal recent-activity band (fixture / mock data — #527).
public struct OperatorActivityStrip: View {
    @Environment(\.arcPalette) private var palette

    public let events: [OperatorActivityEvent]

    public init(events: [OperatorActivityEvent]) {
        self.events = events
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("RECENT ACTIVITY")
                .font(.caption2.weight(.semibold))
                .kerning(0.6)
                .foregroundStyle(palette.textSecondary)
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 10) {
                    ForEach(events) { event in
                        cell(event)
                    }
                }
                .padding(.vertical, 2)
            }
            .accessibilityLabel("Recent activity, \(events.count) sample events")
        }
    }

    private func cell(_ event: OperatorActivityEvent) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(event.timeLabel)
                .font(.caption2.monospacedDigit())
                .foregroundStyle(palette.textSecondary)
            RoundedRectangle(cornerRadius: 3)
                .fill(palette.selection.opacity(0.35))
                .frame(width: 44, height: 36)
                .overlay(alignment: .bottom) {
                    RoundedRectangle(cornerRadius: 3)
                        .fill(palette.rx)
                        .frame(height: 36 * event.barFill)
                }
                .accessibilityHidden(true)
            HStack(spacing: 4) {
                Text(event.kindLabel)
                    .font(.caption2.weight(.semibold))
                Text(event.durationLabel)
                    .font(.caption2.monospacedDigit())
                    .foregroundStyle(palette.textSecondary)
            }
            .foregroundStyle(palette.textPrimary)
        }
        .frame(minWidth: 56)
        .accessibilityElement(children: .combine)
        .accessibilityLabel("\(event.kindLabel), \(event.durationLabel), at \(event.timeLabel)")
    }
}