import ArcCommandDesignSystem
import SwiftUI

public struct OperatorChannelRow: View {
    @Environment(\.arcPalette) private var palette

    public let channel: ArcChannelFixture
    public let isMonitor: Bool
    public let isTransmitDestination: Bool
    public let isFavorite: Bool
    public let monitorVolume: Double
    public let monitorMuted: Bool
    public let onSelectTransmit: () -> Void
    public let onToggleMonitor: () -> Void
    public let onToggleFavorite: () -> Void
    public let onMonitorVolumeChange: (Double) -> Void
    public let onMonitorMutedChange: (Bool) -> Void

    public init(
        channel: ArcChannelFixture,
        isMonitor: Bool,
        isTransmitDestination: Bool,
        isFavorite: Bool = false,
        monitorVolume: Double = 1,
        monitorMuted: Bool = false,
        onSelectTransmit: @escaping () -> Void,
        onToggleMonitor: @escaping () -> Void,
        onToggleFavorite: @escaping () -> Void = {},
        onMonitorVolumeChange: @escaping (Double) -> Void = { _ in },
        onMonitorMutedChange: @escaping (Bool) -> Void = { _ in }
    ) {
        self.channel = channel
        self.isMonitor = isMonitor
        self.isTransmitDestination = isTransmitDestination
        self.isFavorite = isFavorite
        self.monitorVolume = monitorVolume
        self.monitorMuted = monitorMuted
        self.onSelectTransmit = onSelectTransmit
        self.onToggleMonitor = onToggleMonitor
        self.onToggleFavorite = onToggleFavorite
        self.onMonitorVolumeChange = onMonitorVolumeChange
        self.onMonitorMutedChange = onMonitorMutedChange
    }

    public var body: some View {
        HStack(spacing: 8) {
            Button(action: onToggleFavorite) {
                Image(systemName: isFavorite ? "star.fill" : "star")
                    .font(.body.weight(.semibold))
                    .foregroundStyle(isFavorite ? palette.selection : palette.textSecondary)
                    .frame(width: ArcMetrics.minTouchTarget, height: ArcMetrics.minTouchTarget)
            }
            .buttonStyle(.plain)
            .accessibilityLabel(isFavorite ? "Favorited \(channel.name)" : "Favorite \(channel.name)")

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

            if isMonitor {
                VStack(alignment: .leading, spacing: 4) {
                    Toggle(isOn: Binding(
                        get: { monitorMuted },
                        set: { onMonitorMutedChange($0) }
                    )) {
                        Text("Mute")
                            .font(.caption2)
                    }
                    .labelsHidden()
                    .toggleStyle(.switch)
                    .accessibilityLabel("Mute monitor for \(channel.name)")
                    Slider(
                        value: Binding(
                            get: { monitorVolume },
                            set: { onMonitorVolumeChange($0) }
                        ),
                        in: 0...1
                    )
                    .disabled(monitorMuted)
                    .accessibilityLabel("Monitor volume for \(channel.name)")
                }
                .frame(width: 120)
            }
        }
    }

    private var transmitAccessibilityLabel: String {
        if isTransmitDestination {
            return "Transmit destination, \(channel.name)"
        }
        return "Set transmit destination to \(channel.name)"
    }
}