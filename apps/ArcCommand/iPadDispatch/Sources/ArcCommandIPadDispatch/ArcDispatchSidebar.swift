import ArcCommandDesignSystem
import SwiftUI

public struct ArcDispatchSidebar: View {
    @Environment(\.arcPalette) private var palette

    public let siteLabel: String
    public let health: ArcNetworkHealth
    /// Measured signaling latency only; nil when unavailable (never fabricated).
    public let latencyMs: Int?
    public let channels: [ArcChannelFixture]
    public let onSelectChannel: (String) -> Void

    public init(
        siteLabel: String,
        health: ArcNetworkHealth,
        latencyMs: Int? = nil,
        channels: [ArcChannelFixture],
        onSelectChannel: @escaping (String) -> Void
    ) {
        self.siteLabel = siteLabel
        self.health = health
        self.latencyMs = latencyMs
        self.channels = channels
        self.onSelectChannel = onSelectChannel
    }

    public var body: some View {
        List {
            Section {
                ArcNetworkHealthChip(health: health, latencyMs: latencyMs)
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