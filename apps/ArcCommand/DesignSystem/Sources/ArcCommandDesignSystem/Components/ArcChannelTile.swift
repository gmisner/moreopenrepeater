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

            Text(channel.activity.shortLabel)
                .font(.caption.weight(.semibold))
                .foregroundStyle(activityColor)
                .padding(.horizontal, 8)
                .padding(.vertical, 4)
                .background(activityColor.opacity(0.15))
                .clipShape(Capsule())
        }
        .padding(12)
        .frame(minHeight: ArcMetrics.minTouchTarget)
        .background(channel.isSelected ? palette.selection.opacity(0.12) : palette.surfaceElevated)
        .overlay(
            RoundedRectangle(cornerRadius: ArcMetrics.chipCornerRadius)
                .stroke(channel.isSelected ? palette.selection : palette.border, lineWidth: channel.isSelected ? 2 : 1)
        )
        .clipShape(RoundedRectangle(cornerRadius: ArcMetrics.chipCornerRadius))
        .accessibilityElement(children: .combine)
        .accessibilityLabel("\(channel.name), \(channel.frequencyLabel), \(channel.activity.accessibilityLabel)")
        .accessibilityAddTraits(channel.isSelected ? .isSelected : [])
    }

    private var activityIcon: String {
        switch channel.activity {
        case .idle: "waveform.path"
        case .receiving: "antenna.radiowaves.left.and.right"
        case .transmittingConfirmed: "mic.fill"
        }
    }
}