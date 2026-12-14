import SwiftUI

public struct ArcAdaptiveCard<Content: View>: View {
    @Environment(\.arcPalette) private var palette

    private let title: String
    private let subtitle: String?
    private let attention: Bool
    @ViewBuilder private var content: () -> Content

    public init(
        title: String,
        subtitle: String? = nil,
        attention: Bool = false,
        @ViewBuilder content: @escaping () -> Content
    ) {
        self.title = title
        self.subtitle = subtitle
        self.attention = attention
        self.content = content
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            VStack(alignment: .leading, spacing: 4) {
                Text(title.uppercased())
                    .font(.caption2.weight(.semibold))
                    .kerning(0.6)
                    .foregroundStyle(palette.textSecondary)
                if let subtitle {
                    Text(subtitle)
                        .font(.subheadline)
                        .foregroundStyle(palette.textPrimary)
                }
            }
            content()
        }
        .padding(16)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(palette.surface)
        .overlay(
            RoundedRectangle(cornerRadius: ArcMetrics.cardCornerRadius)
                .stroke(attention ? palette.fault.opacity(0.7) : palette.border, lineWidth: 1)
        )
        .clipShape(RoundedRectangle(cornerRadius: ArcMetrics.cardCornerRadius))
    }
}