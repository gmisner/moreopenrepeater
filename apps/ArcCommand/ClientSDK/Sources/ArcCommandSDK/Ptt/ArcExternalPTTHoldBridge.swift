import Foundation

/// Momentary accessory button semantics for lab/mock ingestion only ([#538](https://github.com/gmisner/moreopenrepeater/issues/538)).
/// Maps to `ArcPTTHoldController` / `ArcSessionCoordinator` — never a grant, latch, or toggle TX.
public enum ArcExternalPTTAccessorySignal: Equatable, Sendable {
    case pttPressed
    case pttReleased
    case accessoryLinkLost
    case audioRouteLost
    case applicationSuspended
    /// Explicit no-op: audio route/session activation must not start transmit ([#533](https://github.com/gmisner/moreopenrepeater/issues/533)).
    case audioSessionActivated
}

/// Fail-safe reasons that end local accessory intent and stop hold-driven renewals ([#538](https://github.com/gmisner/moreopenrepeater/issues/538)).
public enum ArcExternalPTTAccessoryInterrupt: Equatable, Sendable {
    case accessoryLinkLost
    case audioRouteLost
    case applicationSuspended
    case profileOrSessionChanged
    case transmitRevoked
}

/// Maps external PTT accessory events onto `ArcPTTHoldController` without bypassing
/// Hub screening or `SimulatedCorePTTArbiter` grant semantics ([#530](https://github.com/gmisner/moreopenrepeater/issues/530)).
@MainActor
public final class ArcExternalPTTHoldBridge {
    public let hold: ArcPTTHoldController
    private var policy: ArcExternalPTTAccessoryPolicy
    private var buttonDown = false
    private var armedForFreshPress = true
    private var pressArmEpoch: UInt64 = 0

    public private(set) var lastPressRejected = false

    public init(hold: ArcPTTHoldController, policy: ArcExternalPTTAccessoryPolicy = .labDefault) {
        self.hold = hold
        self.policy = policy
    }

    public init(
        coordinator: ArcSessionCoordinator,
        directoryStore: ArcDirectoryStore,
        policy: ArcExternalPTTAccessoryPolicy = .labDefault,
        feedback: ArcPTTPermitFeedback = ArcNoOpPTTPermitFeedback(),
        now: @escaping () -> Date = { Date() }
    ) {
        self.hold = ArcPTTHoldController(
            coordinator: coordinator,
            directoryStore: directoryStore,
            feedback: feedback,
            now: now
        )
        self.policy = policy
    }

    public func applyHubCapabilities(_ capabilityStrings: [String]) {
        policy.capabilities = ArcExternalPTTAccessoryCapabilities.parse(capabilityStrings)
    }

    public func updatePolicy(_ policy: ArcExternalPTTAccessoryPolicy) {
        self.policy = policy
    }

    public var isArmedForFreshPress: Bool { armedForFreshPress }

    public func handle(_ signal: ArcExternalPTTAccessorySignal) async {
        switch signal {
        case .pttPressed:
            await handlePress()
        case .pttReleased:
            await handleRelease()
        case .audioSessionActivated:
            break
        case .accessoryLinkLost:
            await endLocalIntent(for: .accessoryLinkLost)
        case .audioRouteLost:
            await endLocalIntent(for: .audioRouteLost)
        case .applicationSuspended:
            await endLocalIntent(for: .applicationSuspended)
        }
    }

    public func endLocalIntent(for reason: ArcExternalPTTAccessoryInterrupt) async {
        _ = reason
        buttonDown = false
        armedForFreshPress = false
        await hold.fingerDownEnded()
    }

    /// Profile switch, session lease loss, or reconnect — require release edge before the next press.
    public func notifyProfileOrSessionChanged() async {
        pressArmEpoch &+= 1
        await endLocalIntent(for: .profileOrSessionChanged)
    }

    public func notifyTransmitRevoked() async {
        await endLocalIntent(for: .transmitRevoked)
    }

    private func handlePress() async {
        lastPressRejected = false
        guard policy.capabilities.enabled else {
            lastPressRejected = true
            return
        }
        guard policy.isApplicationForeground() else {
            lastPressRejected = true
            return
        }
        guard armedForFreshPress else {
            lastPressRejected = true
            return
        }
        guard !buttonDown else {
            lastPressRejected = true
            return
        }
        guard hold.canBeginTransmit else {
            lastPressRejected = true
            return
        }
        guard case .idle = hold.phase else {
            lastPressRejected = true
            return
        }

        let epochAtPress = pressArmEpoch
        buttonDown = true
        guard epochAtPress == pressArmEpoch else {
            buttonDown = false
            lastPressRejected = true
            return
        }
        await hold.fingerDownBegan()
    }

    private func handleRelease() async {
        buttonDown = false
        armedForFreshPress = true
        await hold.fingerDownEnded()
    }
}