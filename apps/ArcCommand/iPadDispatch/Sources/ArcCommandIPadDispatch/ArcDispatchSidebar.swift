import ArcCommandDesignSystem
import SwiftUI

public struct ArcDispatchSidebar: View {
    @Environment(\.arcPalette) private var palette

    public let siteLabel: String
    public let health: ArcNetworkHealth
    public let channels: [ArcChannelFixture]
    public let onSelectChannel: (String) -> Void

    public init(
        siteLabel: String,
        health: ArcNetworkHealth,
        channels: [ArcChannelFixture],
        onSelectChannel: @escaping (String) -> Void
    ) {
        self.siteLabel = siteLabel
        self.health = health
        self.channels = channels
        self.onSelectChannel = onSelectChannel
    }

    public var body: some View {
        List {
            Section {
                ArcNetworkHealthChip(health: health, latencyMs: health == .healthy ? 42 : nil)
            } header: {
                Text(siteLabel)
            }
            Section("Channels") {
                ForEach(channels) { channel in
                    Button {
                        onSelectChannel(channel.id)
                    } label: {
                        ArcChannelTile(channel: channel)
                    }
                    .buttonStyle(.plain)
                    .listRowBackground(palette.surface)
                }
            }
        }
        .listStyle(.sidebar)
        .scrollContentBackground(.hidden)
        .background(palette.surface)
    }
}