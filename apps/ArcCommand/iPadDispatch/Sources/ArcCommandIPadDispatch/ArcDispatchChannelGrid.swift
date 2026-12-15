import ArcCommandDesignSystem
import SwiftUI

public struct ArcDispatchChannelGrid: View {
    @Environment(\.arcPalette) private var palette

    public let channels: [ArcChannelFixture]
    public let onSelectTransmit: (String) -> Void
    public let onToggleMonitor: (String) -> Void

    public init(
        channels: [ArcChannelFixture],
        onSelectTransmit: @escaping (String) -> Void,
        onToggleMonitor: @escaping (String) -> Void
    ) {
        self.channels = channels
        self.onSelectTransmit = onSelectTransmit
        self.onToggleMonitor = onToggleMonitor
    }

    private var columns: [GridItem] {
        [GridItem(.adaptive(minimum: 300), spacing: 12)]
    }

    public var body: some View {
        LazyVGrid(columns: columns, spacing: 12) {
            ForEach(channels) { channel in
                channelCard(channel)
            }
        }
    }

    private func channelCard(_ channel: ArcChannelFixture) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            ArcChannelTile(channel: channel)
            HStack(spacing: 8) {
                Button("Set TX dest") {
                    onSelectTransmit(channel.id)
                }
                .buttonStyle(.bordered)
                .tint(palette.txConfirmed)
                .disabled(channel.availability == .offline || channel.availability == .unavailable)

                Button(channel.isMonitoring ? "Stop monitor" : "Monitor") {
                    onToggleMonitor(channel.id)
                }
                .buttonStyle(.bordered)
                .tint(palette.selection)
            }
            .font(.caption.weight(.semibold))
            .frame(minHeight: ArcMetrics.minTouchTarget, alignment: .leading)
        }
    }
}