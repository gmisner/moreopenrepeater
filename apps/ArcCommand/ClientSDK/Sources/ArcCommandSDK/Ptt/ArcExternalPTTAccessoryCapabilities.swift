import Foundation

/// Parsed `hub.welcome` capability for external PTT accessory ingress ([#538](https://github.com/gmisner/moreopenrepeater/issues/538)).
/// Production devices require a supported public Apple accessory API, this declared capability, and signed-iPhone bench
/// evidence separate from mock Hub/core simulation ([#533](https://github.com/gmisner/moreopenrepeater/issues/533)).
public struct ArcExternalPTTAccessoryCapabilities: Sendable, Hashable {
    public var enabled: Bool

    public init(enabled: Bool = false) {
        self.enabled = enabled
    }

    /// Lab/mock Hub flag — not authorization to ship a physical driver.
    public static let labMockEnabled = ArcExternalPTTAccessoryCapabilities(enabled: true)

    public static func parse(_ capabilities: [String]) -> ArcExternalPTTAccessoryCapabilities {
        let normalized = Set(capabilities.map { $0.trimmingCharacters(in: .whitespacesAndNewlines).lowercased() })
        let enabled = normalized.contains("accessory.ptt.lab") || normalized.contains("accessory.ptt")
        return ArcExternalPTTAccessoryCapabilities(enabled: enabled)
    }
}