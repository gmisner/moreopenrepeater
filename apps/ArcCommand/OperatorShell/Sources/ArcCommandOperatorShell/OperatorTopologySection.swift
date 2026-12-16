import ArcCommandDesignSystem
import ArcCommandSDK
import SwiftUI

struct OperatorTopologySection: View {
    let rows: [ArcTopologyListRow]
    let mapAnnotations: [ArcTopologyMapAnnotation]

    var body: some View {
        ArcAdaptiveCard(title: "Network topology", subtitle: topologySubtitle) {
            if rows.isEmpty {
                Text("No authorized topology rows yet")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            } else {
                VStack(alignment: .leading, spacing: 8) {
                    ForEach(rows.prefix(8)) { row in
                        HStack(alignment: .top, spacing: 8) {
                            Image(systemName: row.freshness.systemImageName)
                                .accessibilityHidden(true)
                            VStack(alignment: .leading, spacing: 2) {
                                Text(row.title)
                                    .font(.subheadline.weight(.semibold))
                                if let subtitle = row.subtitle {
                                    Text(subtitle)
                                        .font(.caption2)
                                        .foregroundStyle(.secondary)
                                }
                                Text("\(row.freshness.statusLabel) · \(row.kind.rawValue)")
                                    .font(.caption2.monospaced())
                            }
                            Spacer(minLength: 0)
                        }
                        .accessibilityElement(children: .combine)
                        .accessibilityLabel(ArcTopologyPresentation.rowAccessibilityLabel(row))
                    }
                    if !mapAnnotations.isEmpty {
                        Text("\(mapAnnotations.count) site(s) with published coordinates for map")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                }
            }
        }
    }

    private var topologySubtitle: String {
        if mapAnnotations.isEmpty {
            return "Sites, peers, and bridges (coordinates optional)"
        }
        return "\(rows.count) row(s), \(mapAnnotations.count) map-ready"
    }
}