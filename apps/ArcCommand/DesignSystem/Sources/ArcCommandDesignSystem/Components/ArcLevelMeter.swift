import SwiftUI

/// Audio / signal level meter for fixtures. Values are normalized 0…1 sample data.
public struct ArcLevelMeter: View {
    @Environment(\.arcPalette) private var palette

    public let label: String
    public let level: Double
    public let activity: ArcRadioActivity

    public init(label: String, level: Double, activity: ArcRadioActivity) {
        self.label = label
        self.level = min(1, max(0, level))
        self.activity = activity
    }

    private var fillColor: Color {
        switch activity {
        case .idle: palette.idle
        case .receiving: palette.rx
        case .transmittingConfirmed: palette.txConfirmed
        }
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text(label)
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(palette.textSecondary)
                Spacer()
                Text(activity.shortLabel)
                    .font(.caption2.weight(.bold))
                    .foregroundStyle(fillColor)
            }
            GeometryReader { geo in
                ZStack(alignment: .leading) {
                    RoundedRectangle(cornerRadius: 4)
                        .fill(palette.idle.opacity(0.35))
                    RoundedRectangle(cornerRadius: 4)
                        .fill(fillColor)
                        .frame(width: geo.size.width * level)
                }
            }
            .frame(height: 10)
            .accessibilityRepresentation {
                Slider(value: .constant(level), in: 0...1)
            }
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel("\(label) meter, \(activity.accessibilityLabel), \(Int(level * 100)) percent sample level")
    }
}