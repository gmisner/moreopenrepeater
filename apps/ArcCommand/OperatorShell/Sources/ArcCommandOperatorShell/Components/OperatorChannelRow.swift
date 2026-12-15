import ArcCommandDesignSystem
import SwiftUI

public struct OperatorChannelRow: View {
    @Environment(\.arcPalette) private var palette

    public let channel: ArcChannelFixture
    public let isMonitor: Bool
    public let isTransmitDestination: Bool
    public let onSelectTransmit: () -> Void
    public let onToggleMonitor: () -> Void

    public init(
        channel: ArcChannelFixture,
        isMonitor: Bool,
        isTransmitDestination: Bool,
        onSelectTransmit: @escaping () -> Void,
        onToggleMonitor: @escaping () -> Void
    ) {
        self.channel = channel
        self.isMonitor = isMonitor
        self.isTransmitDestination = isTransmitDestination
        self.onSelectTransmit = onSelectTransmit
        self.onToggleMonitor = onToggleMonitor
    }

    public var body: some View {
        HStack(spacing: 8) {
            Button(action: onToggleMonitor) {
                Image(systemName: isMonitor ? "ear.fill" : "ear")
                    .font(.body.weight(.semibold))
                    .foregroundStyle(isMonitor ? palette.selection : palette.textSecondary)
                    .frame(width: ArcMetrics.minTouchTarget, height: ArcMetrics.minTouchTarget)
            }
            .buttonStyle(.plain)
            .accessibilityLabel(isMonitor ? "Monitoring \(channel.name), double tap to stop" : "Not monitoring \(channel.name), double tap to monitor")

            Button(action: onSelectTransmit) {
                ArcChannelTile(channel: channel)
                    .overlay(alignment: .topTrailing) {
                        if isTransmitDestination {
                            Text("TX")
                                .font(.caption2.weight(.bold))
                                .padding(.horizontal, 6)
                                .padding(.vertical, 2)
                                .background(palette.txConfirmed)
                                .foregroundStyle(palette.onStatus)
                                .clipShape(Capsule())
                                .padding(8)
                                .accessibilityHidden(true)
                        }
                    }
            }
            .buttonStyle(.plain)
            .accessibilityLabel(transmitAccessibilityLabel)
        }
    }

    private var transmitAccessibilityLabel: String {
        if isTransmitDestination {
            return "Transmit destination, \(channel.name)"
        }
        return "Set transmit destination to \(channel.name)"
    }
}