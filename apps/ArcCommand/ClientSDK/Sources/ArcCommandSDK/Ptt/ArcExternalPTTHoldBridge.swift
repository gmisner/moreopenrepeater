import Foundation

/// Accessory button semantics for lab/mock ingestion only ([#538](https://github.com/gmisner/moreopenrepeater/issues/538)).
/// Production drivers (BLE/HID/MFi) stay behind spikes [#533](https://github.com/gmisner/moreopenrepeater/issues/533).
public enum ArcExternalPTTAccessorySignal: Equatable, Sendable {
    case pttPressed
    case pttReleased
    /// Accessory unpaired, out of range, or cable pulled — fail-safe unkey (#530).
    case accessoryLinkLost
}

/// Maps external PTT accessory events onto `ArcPTTHoldController` without bypassing
/// Hub screening or `SimulatedCorePTTArbiter` grant semantics ([#530](https://github.com/gmisner/moreopenrepeater/issues/530)).
@MainActor
public final class ArcExternalPTTHoldBridge {
    public let hold: ArcPTTHoldController

    public init(hold: ArcPTTHoldController) {
        self.hold = hold
    }

    public init(
        coordinator: ArcSessionCoordinator,
        directoryStore: ArcDirectoryStore,
        feedback: ArcPTTPermitFeedback = ArcNoOpPTTPermitFeedback(),
        now: @escaping () -> Date = { Date() }
    ) {
        self.hold = ArcPTTHoldController(
            coordinator: coordinator,
            directoryStore: directoryStore,
            feedback: feedback,
            now: now
        )
    }

    public func handle(_ signal: ArcExternalPTTAccessorySignal) async {
        switch signal {
        case .pttPressed:
            await hold.fingerDownBegan()
        case .pttReleased:
            await hold.fingerDownEnded()
        case .accessoryLinkLost:
            await unkeyForAccessoryLoss()
        }
    }

    private func unkeyForAccessoryLoss() async {
        switch hold.phase {
        case .granted, .requesting:
            await hold.fingerDownEnded()
        case .expiredHold:
            await hold.fingerDownCancelled()
        case .idle:
            await hold.fingerDownCancelled()
        }
    }
}