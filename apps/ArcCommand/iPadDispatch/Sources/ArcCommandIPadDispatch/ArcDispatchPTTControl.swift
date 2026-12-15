import ArcCommandDesignSystem
import SwiftUI

/// Hold-to-talk wrapper for dispatch TX panel (lab / Mock Hub).
public struct ArcDispatchPTTControl: View {
    public let phase: ArcPTTPhase
    public let isEnabled: Bool
    public let onPress: () -> Void
    public let onRelease: () -> Void

    public init(
        phase: ArcPTTPhase,
        isEnabled: Bool,
        onPress: @escaping () -> Void,
        onRelease: @escaping () -> Void
    ) {
        self.phase = phase
        self.isEnabled = isEnabled
        self.onPress = onPress
        self.onRelease = onRelease
    }

    public var body: some View {
        ArcPTTControl(phase: phase, isInteractive: isEnabled)
            .overlay {
                if isEnabled {
                    holdGestureCapture
                }
            }
    }

    private var holdGestureCapture: some View {
        Color.clear
            .contentShape(Rectangle())
            .gesture(
                DragGesture(minimumDistance: 0)
                    .onChanged { _ in onPress() }
                    .onEnded { _ in onRelease() }
            )
            .accessibilityHidden(true)
    }
}