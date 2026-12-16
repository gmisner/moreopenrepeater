import ArcCommandDesignSystem
import ArcCommandSDK
import SwiftUI

public struct ArcDispatchDiagnosticsRow: View {
    @Environment(\.arcPalette) private var palette

    public let summary: ArcConnectionQualityPresentation.Summary

    public init(summary: ArcConnectionQualityPresentation.Summary) {
        self.summary = summary
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Label(summary.statusLabel, systemImage: "waveform.path.ecg")
                .font(.caption.weight(.semibold))
            Text(summary.detailLabel)
                .font(.caption2)
                .foregroundStyle(palette.textSecondary)
            Text(summary.reconnectLabel)
                .font(.caption2)
                .foregroundStyle(palette.textSecondary)
        }
        .padding(.vertical, 4)
        .accessibilityElement(children: .combine)
        .accessibilityLabel("\(summary.statusLabel), \(summary.detailLabel), \(summary.reconnectLabel)")
    }
}