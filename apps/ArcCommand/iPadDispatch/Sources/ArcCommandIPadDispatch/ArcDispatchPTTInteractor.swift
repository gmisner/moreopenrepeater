import ArcCommandSDK
import Foundation

/// Hold-to-talk against Mock Hub — never shows confirmed TX before grant (#528 / #530).
@MainActor
public final class ArcDispatchPTTInteractor {
    private let hold: ArcPTTHoldController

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

    public var canBeginTransmit: Bool { hold.canBeginTransmit }

    public func beginHold() async {
        await hold.fingerDownBegan()
    }

    public func cancelHold() async {
        await hold.fingerDownCancelled()
    }

    public func endHold() async {
        await hold.fingerDownEnded()
    }
}