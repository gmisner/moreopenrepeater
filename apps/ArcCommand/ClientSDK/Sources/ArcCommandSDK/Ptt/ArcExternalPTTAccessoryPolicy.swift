import Foundation

/// Runtime policy for accessory → hold intent ([#538](https://github.com/gmisner/moreopenrepeater/issues/538)).
public struct ArcExternalPTTAccessoryPolicy: Sendable {
    public var capabilities: ArcExternalPTTAccessoryCapabilities
    /// Foreground-first: accessory press is ignored when false until a supported background path is proven ([#533](https://github.com/gmisner/moreopenrepeater/issues/533)).
    public var isApplicationForeground: @Sendable () -> Bool

    public init(
        capabilities: ArcExternalPTTAccessoryCapabilities,
        isApplicationForeground: @escaping @Sendable () -> Bool = { true }
    ) {
        self.capabilities = capabilities
        self.isApplicationForeground = isApplicationForeground
    }

    public static let labDefault = ArcExternalPTTAccessoryPolicy(
        capabilities: .labMockEnabled,
        isApplicationForeground: { true }
    )
}