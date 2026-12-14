import SwiftUI

public struct ArcNetworkHealthChip: View {
    @Environment(\.arcPalette) private var palette

    public let health: ArcNetworkHealth
    public let latencyMs: Int?

    public init(health: ArcNetworkHealth, latencyMs: Int? = nil) {
        self.health = health
        self.latencyMs = latencyMs
    }

    public var body: some View {
        HStack(spacing: 6) {
            Image(systemName: iconName)
                .foregroundStyle(tint)
                .accessibilityHidden(true)
            Text(health.label)
                .font(.caption.weight(.semibold))
            if let latencyMs {
                Text("\(latencyMs) ms")
                    .font(.caption2.monospacedDigit())
                    .foregroundStyle(palette.textSecondary)
            }
        }
        .foregroundStyle(tint)
        .padding(.horizontal, 10)
        .padding(.vertical, 6)
        .frame(minHeight: 32)
        .background(tint.opacity(0.12))
        .overlay(
            Capsule().stroke(tint.opacity(0.45), lineWidth: 1)
        )
        .clipShape(Capsule())
        .accessibilityElement(children: .combine)
        .accessibilityLabel(chipAccessibilityLabel)
    }

    private var tint: Color {
        switch health {
        case .healthy: palette.rx
        case .degraded: palette.txConfirmed
        case .offline: palette.fault
        }
    }

    private var iconName: String {
        switch health {
        case .healthy: "checkmark.circle.fill"
        case .degraded: "exclamationmark.circle.fill"
        case .offline: "xmark.circle.fill"
        }
    }

    private var chipAccessibilityLabel: String {
        if let latencyMs {
            return "\(health.accessibilityLabel), sample latency \(latencyMs) milliseconds"
        }
        return health.accessibilityLabel
    }
}