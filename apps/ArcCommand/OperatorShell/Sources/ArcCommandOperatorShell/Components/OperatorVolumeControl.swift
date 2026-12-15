import ArcCommandDesignSystem
import SwiftUI

/// Lab listen level — not wired to AVAudioEngine in CI (#527).
public struct OperatorVolumeControl: View {
    @Environment(\.arcPalette) private var palette
    @Binding public var level: Double

    public init(level: Binding<Double>) {
        _level = level
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Label("Listen volume", systemImage: "speaker.wave.2.fill")
                .font(.subheadline.weight(.medium))
                .foregroundStyle(palette.textPrimary)
            Slider(value: $level, in: 0...1)
                .frame(minHeight: ArcMetrics.minTouchTarget)
                .accessibilityLabel("Listen volume")
                .accessibilityValue("\(Int(level * 100)) percent")
        }
    }
}