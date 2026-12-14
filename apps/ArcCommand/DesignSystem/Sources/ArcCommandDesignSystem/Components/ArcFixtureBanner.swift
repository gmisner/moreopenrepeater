import SwiftUI

/// Marks previews and fixtures — never present sample metrics as live production data.
public struct ArcFixtureBanner: View {
    @Environment(\.arcPalette) private var palette

    public init() {}

    public var body: some View {
        HStack(spacing: ArcMetrics.controlSpacing) {
            Image(systemName: "exclamationmark.triangle.fill")
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text("CONCEPT · SAMPLE DATA")
                    .font(.caption.weight(.semibold))
                Text("Not connected to a repeater or hub.")
                    .font(.caption2)
            }
            Spacer(minLength: 0)
        }
        .foregroundStyle(palette.txConfirmed)
        .padding(.horizontal, 12)
        .padding(.vertical, 8)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(palette.txConfirmed.opacity(0.12))
        .overlay(
            RoundedRectangle(cornerRadius: ArcMetrics.chipCornerRadius)
                .stroke(palette.txConfirmed.opacity(0.45), lineWidth: 1)
        )
        .accessibilityElement(children: .combine)
        .accessibilityLabel("Concept sample data. Not connected to a repeater or hub.")
    }
}