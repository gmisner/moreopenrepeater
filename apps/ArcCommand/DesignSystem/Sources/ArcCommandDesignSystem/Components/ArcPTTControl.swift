import SwiftUI

/// Push-to-talk control UI. Confirmed TX chrome appears only in `.granted` (after grant ack).
public struct ArcPTTControl: View {
    @Environment(\.arcPalette) private var palette

    public let phase: ArcPTTPhase
    public let isInteractive: Bool
    public let onPress: (() -> Void)?
    public let onRelease: (() -> Void)?

    public init(
        phase: ArcPTTPhase,
        isInteractive: Bool = false,
        onPress: (() -> Void)? = nil,
        onRelease: (() -> Void)? = nil
    ) {
        self.phase = phase
        self.isInteractive = isInteractive
        self.onPress = onPress
        self.onRelease = onRelease
    }

    public var body: some View {
        VStack(spacing: 12) {
            Button(action: {}) {
                VStack(spacing: 8) {
                    Image(systemName: buttonIcon)
                        .font(.title2.weight(.bold))
                    Text(phase.operatorLabel)
                        .font(.headline)
                    Text(secondaryCaption)
                        .font(.caption)
                        .multilineTextAlignment(.center)
                }
                .foregroundStyle(foregroundOnButton)
                .frame(maxWidth: .infinity)
                .frame(minHeight: 88)
                .padding(.vertical, 8)
                .background(buttonBackground)
                .overlay(
                    RoundedRectangle(cornerRadius: 14)
                        .stroke(borderColor, lineWidth: showsConfirmedTXChrome ? 3 : 1)
                )
                .clipShape(RoundedRectangle(cornerRadius: 14))
            }
            .buttonStyle(.plain)
            .disabled(!isInteractive || phase == .offline || phase == .stale)
            .simultaneousGesture(
                DragGesture(minimumDistance: 0)
                    .onChanged { _ in
                        guard isInteractive else { return }
                        onPress?()
                    }
                    .onEnded { _ in
                        guard isInteractive else { return }
                        onRelease?()
                    }
            )
            .accessibilityLabel(phase.accessibilityLabel)
            .accessibilityHint(isInteractive ? "Hold to request transmit" : "Disabled in concept preview")

            statusRow
        }
    }

    private var showsConfirmedTXChrome: Bool {
        phase == .granted
    }

    private var buttonBackground: Color {
        switch phase {
        case .idle, .releasing: palette.surfaceElevated
        case .request: palette.selection.opacity(0.25)
        case .granted: palette.txConfirmed
        case .denied: palette.fault.opacity(0.2)
        case .offline, .stale: palette.idle.opacity(0.35)
        }
    }

    private var borderColor: Color {
        switch phase {
        case .idle, .releasing: palette.border
        case .request: palette.selection
        case .granted: palette.txConfirmed
        case .denied: palette.fault
        case .offline, .stale: palette.idle
        }
    }

    private var foregroundOnButton: Color {
        switch phase {
        case .granted: palette.onStatus
        case .offline, .stale: palette.textSecondary
        default: palette.textPrimary
        }
    }

    private var buttonIcon: String {
        switch phase {
        case .idle: "mic.slash"
        case .request: "hourglass"
        case .granted: "mic.fill"
        case .denied: "hand.raised.fill"
        case .releasing: "arrow.down.circle"
        case .offline: "wifi.slash"
        case .stale: "clock.badge.exclamationmark"
        }
    }

    private var secondaryCaption: String {
        switch phase {
        case .idle: "Awaiting hub grant before TX"
        case .request: "Waiting for grant acknowledgment"
        case .granted: "TX confirmed — sample fixture"
        case .denied: "Try again when clear"
        case .releasing: "Ending transmit"
        case .offline: "Reconnect to ARC Command Hub"
        case .stale: "Refresh hub session"
        }
    }

    private var statusRow: some View {
        HStack(spacing: 8) {
            ForEach(ArcPTTPhase.allCases.filter { [.idle, .request, .granted, .denied].contains($0) }, id: \.self) { step in
                HStack(spacing: 4) {
                    Circle()
                        .fill(step == phase ? palette.selection : palette.idle.opacity(0.6))
                        .frame(width: 8, height: 8)
                    Text(step.rawValue)
                        .font(.caption2)
                        .foregroundStyle(step == phase ? palette.textPrimary : palette.textSecondary)
                }
            }
        }
        .accessibilityHidden(true)
    }
}