import ArcCommandDesignSystem
import SwiftUI

/// Persistent lab chrome — Mock Hub only, never production.
struct LabMockHubBanner: View {
    @Environment(\.arcPalette) private var palette

    var body: some View {
        HStack(spacing: ArcMetrics.controlSpacing) {
            Image(systemName: "flask.fill")
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text("LAB · MOCK HUB")
                    .font(.caption.weight(.semibold))
                Text("In-memory simulator. No live hub, credentials, WebRTC, or RF.")
                    .font(.caption2)
            }
            Spacer(minLength: 0)
        }
        .foregroundStyle(palette.txConfirmed)
        .padding(.horizontal, 12)
        .padding(.vertical, 8)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(palette.txConfirmed.opacity(0.14))
        .overlay(
            RoundedRectangle(cornerRadius: ArcMetrics.chipCornerRadius)
                .stroke(palette.txConfirmed.opacity(0.5), lineWidth: 1)
        )
        .accessibilityElement(children: .combine)
        .accessibilityLabel(
            "Lab mock hub. In-memory simulator. No live hub, credentials, WebRTC, or radio frequency."
        )
    }
}