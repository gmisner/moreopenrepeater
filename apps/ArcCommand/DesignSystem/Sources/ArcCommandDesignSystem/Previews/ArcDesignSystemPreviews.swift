#if DEBUG
import SwiftUI

#Preview("Gallery · Dark") {
    ArcComponentGallery()
        .arcTheme(.dark)
}

#Preview("PTT states") {
    ScrollView {
        VStack(alignment: .leading, spacing: 16) {
            ArcFixtureBanner()
            ForEach(ArcPTTPhase.allCases, id: \.self) { phase in
                ArcAdaptiveCard(title: "PTT", subtitle: phase.rawValue) {
                    ArcPTTControl(phase: phase)
                }
            }
        }
        .padding()
    }
    .arcTheme(.dark)
}

#Preview("Radio activity") {
    VStack(spacing: 12) {
        ArcFixtureBanner()
        ForEach(ArcRadioActivity.allCases, id: \.self) { activity in
            ArcChannelTile(
                channel: ArcChannelFixture(
                    id: activity.rawValue,
                    name: "Sample channel",
                    frequencyLabel: "146.520",
                    activity: activity,
                    isSelected: activity == .receiving
                )
            )
        }
    }
    .padding()
    .arcTheme(.dim)
}

#Preview("Themes") {
    TabView {
        ForEach(ArcAppearance.allCases, id: \.self) { appearance in
            ArcComponentGallery()
                .arcTheme(appearance)
                .tabItem { Text(appearance.displayName) }
        }
    }
}

#Preview("Network & scan") {
    HStack {
        ArcNetworkHealthChip(health: .healthy, latencyMs: 38)
        ArcNetworkHealthChip(health: .degraded, latencyMs: 240)
        ArcNetworkHealthChip(health: .offline)
    }
    .padding()
    .arcTheme(.light)
}
#endif