import Foundation

/// Redacts secrets and forbidden payloads from diagnostic exports (#537).
public enum ArcDiagnosticsRedaction {
    private static let secretSubstrings = [
        "bearer ",
        "authorization:",
        "lease_token",
        "access_token",
        "refresh_token",
        "id_token",
    ]

    public static func redactString(_ raw: String) -> String {
        let value = raw
        for needle in secretSubstrings {
            if value.localizedCaseInsensitiveContains(needle) {
                return "[REDACTED]"
            }
        }
        if value.hasPrefix("eyJ") && value.count > 20 {
            return "[REDACTED_JWT]"
        }
        return value
    }

    public static func redactExportRoot(_ export: ArcDiagnosticsExportDocument) -> ArcDiagnosticsExportDocument {
        var copy = export
        copy.sessionLeaseToken = nil
        copy.bearerAuthorization = nil
        copy.events = copy.events.map(redactEvent)
        return copy
    }

    public static func redactEvent(_ event: ArcDiagnosticsEvent) -> ArcDiagnosticsEvent {
        var e = event
        if let code = e.detailCode {
            e.detailCode = redactString(code)
        }
        return e
    }

    public static func scrubSignalingPayloadPreview(_ data: Data) -> String? {
        guard let text = String(data: data, encoding: .utf8) else { return nil }
        let lower = text.lowercased()
        if lower.contains("audio") || lower.contains("opus") && lower.contains("payload") {
            return nil
        }
        for forbidden in ["access_token", "refresh_token", "lease_token", "bearer"] {
            if lower.contains(forbidden) {
                return "[REDACTED]"
            }
        }
        return String(text.prefix(120))
    }
}