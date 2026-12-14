import SwiftUI

public struct ArcChannelTile: View {
    @Environment(\.arcPalette) private var palette

    public let channel: ArcChannelFixture

    public init(channel: ArcChannelFixture) {
        self.channel = channel
    }

    private var activityColor: Color {
        switch channel.activity {
        case .idle: palette.idle
        case .receiving: palette.rx
        case .transmittingConfirmed: palette.txConfirmed
        }
    }

    public var body: some View {
        HStack(spacing: 12) {
            Image(systemName: activityIcon)
                .font(.body.weight(.semibold))
                .foregroundStyle(activityColor)
                .frame(width: 28, height: 28)
                .accessibilityHidden(true)

            VStack(alignment: .leading, spacing: 2) {
                Text(channel.name)
                    .font(.body.weight(.medium))
                    .foregroundStyle(palette.textPrimary)
                Text(channel.frequencyLabel)
                    .font(.caption.monospacedDigit())
                    .foregroundStyle(palette.textSecondary)
            }

            Spacer(minLength: 0)

            VStack(alignment: .trailing, spacing: 4) {
                if channel.availability != .online {
                    Text(channel.availability.label)
                        .font(.caption2.weight(.semibold))
                        .foregroundStyle(availabilityColor)
                        .padding(.horizontal, 6)
                        .padding(.vertical, 2)
                        .background(availabilityColor.opacity(0.15))
                        .clipShape(Capsule())
                }
                Text(channel.activity.shortLabel)
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(activityColor)
                    .padding(.horizontal, 8)
                    .padding(.vertical, 4)
                    .background(activityColor.opacity(0.15))
                    .clipShape(Capsule())
            }
        }
        .padding(12)
        .frame(minHeight: ArcMetrics.minTouchTarget)
        .background(channel.isSelected ? palette.selection.opacity(0.12) : palette.surfaceElevated)
        .overlay(
            RoundedRectangle(cornerRadius: ArcMetrics.chipCornerRadius)
                .stroke(channel.isSelected ? palette.selection : palette.border, lineWidth: channel.isSelected ? 2 : 1)
        )
        .clipShape(RoundedRectangle(cornerRadius: ArcMetrics.chipCornerRadius))
        .overlay(alignment: .topLeading) {
            if channel.isTransmitDestination {
                Text("TX dest")
                    .font(.caption2.weight(.bold))
                    .foregroundStyle(palette.txConfirmed)
                    .padding(.horizontal, 6)
                    .padding(.vertical, 2)
                    .background(palette.txConfirmed.opacity(0.2))
                    .clipShape(Capsule())
                    .padding(6)
                    .accessibilityHidden(true)
            }
        }
        .overlay(alignment: .bottomLeading) {
            if channel.isMonitoring {
                Text("Monitor")
                    .font(.caption2.weight(.semibold))
                    .foregroundStyle(palette.selection)
                    .padding(.horizontal, 6)
                    .padding(.vertical, 2)
                    .background(palette.selection.opacity(0.15))
                    .clipShape(Capsule())
                    .padding(6)
                    .accessibilityHidden(true)
            }
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel(tileAccessibilityLabel)
        .accessibilityAddTraits(channel.isSelected ? .isSelected : [])
    }

    private var availabilityColor: Color {
        switch channel.availability {
        case .online: palette.rx
        case .stale: palette.txConfirmed
        case .offline, .unavailable: palette.fault
        }
    }

    private var tileAccessibilityLabel: String {
        var parts = [
            channel.name,
            channel.frequencyLabel,
            channel.availability.accessibilityLabel,
            channel.activity.accessibilityLabel,
        ]
        if channel.isTransmitDestination { parts.append("Transmit destination") }
        if channel.isMonitoring { parts.append("Monitoring") }
        return parts.joined(separator: ", ")
    }

    private var activityIcon: String {
        switch channel.activity {
        case .idle: "waveform.path"
        case .receiving: "antenna.radiowaves.left.and.right"
        case .transmittingConfirmed: "mic.fill"
        }
    }
}