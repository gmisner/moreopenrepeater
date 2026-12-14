import SwiftUI

public struct ArcScanIndicator: View {
    @Environment(\.arcPalette) private var palette

    public let state: ArcScanState

    public init(state: ArcScanState) {
        self.state = state
    }

    public var body: some View {
        HStack(spacing: 8) {
            Image(systemName: iconName)
                .symbolEffect(.variableColor.iterative, isActive: state == .scanning)
                .foregroundStyle(foreground)
                .accessibilityHidden(true)
            Text(state.label)
                .font(.subheadline.weight(.medium))
                .foregroundStyle(palette.textPrimary)
        }
        .padding(.horizontal, 12)
        .frame(minHeight: ArcMetrics.minTouchTarget)
        .background(palette.surfaceElevated)
        .overlay(
            RoundedRectangle(cornerRadius: ArcMetrics.chipCornerRadius)
                .stroke(palette.border, lineWidth: 1)
        )
        .clipShape(RoundedRectangle(cornerRadius: ArcMetrics.chipCornerRadius))
        .accessibilityLabel(state.label)
    }

    private var iconName: String {
        switch state {
        case .stopped: "dot.radiowaves.left.and.right"
        case .scanning: "dot.radiowaves.forward"
        case .paused: "pause.circle"
        }
    }

    private var foreground: Color {
        switch state {
        case .stopped: palette.idle
        case .scanning: palette.selection
        case .paused: palette.txConfirmed
        }
    }
}