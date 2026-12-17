import Foundation

/// In-process fake external PTT button for lab tests ([#538](https://github.com/gmisner/moreopenrepeater/issues/538)).
@MainActor
public final class ArcLabExternalPTTAccessory {
    private let bridge: ArcExternalPTTHoldBridge

    public init(bridge: ArcExternalPTTHoldBridge) {
        self.bridge = bridge
    }

    public var holdBridge: ArcExternalPTTHoldBridge { bridge }

    public func simulatePress() async {
        await bridge.handle(.pttPressed)
    }

    public func simulateRelease() async {
        await bridge.handle(.pttReleased)
    }

    public func simulateDisconnect() async {
        await bridge.handle(.accessoryLinkLost)
    }
}