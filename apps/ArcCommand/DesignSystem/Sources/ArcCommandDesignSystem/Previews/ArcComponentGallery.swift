import SwiftUI

public struct ArcComponentGallery: View {
    @State private var appearance: ArcAppearance = .dark

    public init() {}

    public var body: some View {
        ArcComponentGalleryBody(appearance: $appearance)
            .arcTheme(appearance)
    }
}

private struct ArcComponentGalleryBody: View {
    @Binding var appearance: ArcAppearance
    @Environment(\.arcPalette) private var palette

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 20) {
                ArcFixtureBanner()
                Picker("Theme", selection: $appearance) {
                    ForEach(ArcAppearance.allCases, id: \.self) { mode in
                        Text(mode.displayName).tag(mode)
                    }
                }
                .pickerStyle(.segmented)
                .accessibilityLabel("ARC Command theme")

                ArcAdaptiveCard(title: "Site overview", subtitle: "W7MOR · Sample hub") {
                    VStack(alignment: .leading, spacing: 12) {
                        ArcNetworkHealthChip(health: .healthy, latencyMs: 42)
                        ArcScanIndicator(state: .scanning)
                    }
                }
                ArcAdaptiveCard(title: "Channels", subtitle: "Fixture list") {
                    VStack(spacing: 8) {
                        ArcChannelTile(
                            channel: ArcChannelFixture(
                                id: "1",
                                name: "Linked VHF",
                                frequencyLabel: "443.225+",
                                activity: .receiving,
                                isSelected: true
                            )
                        )
                        ArcChannelTile(
                            channel: ArcChannelFixture(
                                id: "2",
                                name: "UHF backup",
                                frequencyLabel: "447.725+",
                                activity: .idle
                            )
                        )
                    }
                }
                ArcAdaptiveCard(title: "On the air", subtitle: "Speaker identity") {
                    ArcSpeakerIdentity(
                        speaker: ArcSpeakerFixture(callsign: "K7ABC", displayName: "Sample operator"),
                        activity: .receiving
                    )
                }
                ArcAdaptiveCard(title: "Levels", subtitle: "Sample meters") {
                    ArcLevelMeter(label: "RX", level: 0.62, activity: .receiving)
                    ArcLevelMeter(label: "TX", level: 0.0, activity: .idle)
                }
                ArcAdaptiveCard(title: "Push to talk", subtitle: "Granted (confirmed TX)") {
                    ArcPTTControl(phase: .granted)
                }
            }
            .padding()
        }
        .background(palette.background)
    }
}