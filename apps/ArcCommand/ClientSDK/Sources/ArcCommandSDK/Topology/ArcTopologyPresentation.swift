import Foundation

public enum ArcTopologyPresentation {
    public static func listRows(from snapshot: ArcTopologySnapshot) -> [ArcTopologyListRow] {
        snapshot.rows
    }

    public static func mapAnnotations(from snapshot: ArcTopologySnapshot) -> [ArcTopologyMapAnnotation] {
        snapshot.mapAnnotations
    }

    public static func rowAccessibilityLabel(_ row: ArcTopologyListRow) -> String {
        var parts = [row.kind.rawValue.capitalized, row.title, row.freshness.statusLabel]
        if let subtitle = row.subtitle { parts.append(subtitle) }
        return parts.joined(separator: ", ")
    }
}