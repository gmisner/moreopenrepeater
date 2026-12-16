import ArcCommandDesignSystem
import ArcCommandSDK
import SwiftUI

/// Text-first diagnostics summary (icon + labels; not color-only) (#537).
public struct OperatorDiagnosticsRow: View {
    @Environment(\.arcPalette) private var palette

    public let summary: ArcConnectionQualityPresentation.Summary

    public init(summary: ArcConnectionQualityPresentation.Summary) {
        self.summary = summary
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 8) {
                Image(systemName: iconName)
                    .foregroundStyle(palette.textPrimary)
                    .accessibilityHidden(true)
                Text(summary.statusLabel)
                    .font(.subheadline.weight(.semibold))
                Spacer(minLength: 0)
                Text(summary.reconnectLabel)
                    .font(.caption)
                    .foregroundStyle(palette.textSecondary)
            }
            Text(summary.detailLabel)
                .font(.caption)
                .foregroundStyle(palette.textSecondary)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(palette.surfaceElevated)
        .overlay(RoundedRectangle(cornerRadius: 12).stroke(palette.border))
        .accessibilityElement(children: .combine)
        .accessibilityLabel(accessibilityText)
    }

    private var iconName: String {
        switch summary.band {
        case .good: "antenna.radiowaves.left.and.right"
        case .impaired: "exclamationmark.triangle"
        case .offline: "wifi.slash"
        case .unknown: "questionmark.circle"
        }
    }

    private var accessibilityText: String {
        "\(summary.statusLabel). \(summary.detailLabel). \(summary.reconnectLabel)"
    }
}