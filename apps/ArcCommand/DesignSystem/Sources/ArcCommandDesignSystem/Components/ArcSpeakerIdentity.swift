import SwiftUI

public struct ArcSpeakerIdentity: View {
    @Environment(\.arcPalette) private var palette

    public let speaker: ArcSpeakerFixture
    public let activity: ArcRadioActivity

    public init(speaker: ArcSpeakerFixture, activity: ArcRadioActivity) {
        self.speaker = speaker
        self.activity = activity
    }

    private var accent: Color {
        switch activity {
        case .idle: palette.idle
        case .receiving: palette.rx
        case .transmittingConfirmed: palette.txConfirmed
        }
    }

    public var body: some View {
        HStack(spacing: 12) {
            ZStack {
                Circle()
                    .fill(accent.opacity(0.2))
                Image(systemName: activity == .transmittingConfirmed ? "mic.fill" : "person.crop.circle.fill")
                    .foregroundStyle(accent)
            }
            .frame(width: 40, height: 40)
            .accessibilityHidden(true)

            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 6) {
                    Text(speaker.callsign)
                        .font(.headline.monospaced())
                    if speaker.isLocal {
                        Text("YOU")
                            .font(.caption2.weight(.bold))
                            .padding(.horizontal, 6)
                            .padding(.vertical, 2)
                            .background(palette.selection.opacity(0.2))
                            .foregroundStyle(palette.selection)
                            .clipShape(Capsule())
                    }
                }
                if let displayName = speaker.displayName {
                    Text(displayName)
                        .font(.subheadline)
                        .foregroundStyle(palette.textSecondary)
                }
                Text(activity.accessibilityLabel)
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(accent)
            }
            Spacer(minLength: 0)
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel(accessibilitySummary)
    }

    private var accessibilitySummary: String {
        var parts = [speaker.callsign, activity.accessibilityLabel]
        if let displayName = speaker.displayName { parts.insert(displayName, at: 1) }
        if speaker.isLocal { parts.append("Local operator") }
        return parts.joined(separator: ", ")
    }
}