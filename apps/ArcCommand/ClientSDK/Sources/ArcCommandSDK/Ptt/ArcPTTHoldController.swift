import Foundation

/// Touch orchestration only — committed PTT state and renewals live in `ArcSessionCoordinator` (#530).
@MainActor
public final class ArcPTTHoldController: ArcPTTCommitObserver {
    public enum HoldPhase: Equatable, Sendable {
        case idle
        case requesting
        case granted(grantID: String)
        case expiredHold
    }

    private let coordinator: ArcSessionCoordinator
    private let directoryStore: ArcDirectoryStore
    private let feedback: ArcPTTPermitFeedback
    private let now: () -> Date
    private var idempotencyCounter = 0
    private var fingerDown = false
    private(set) var phase: HoldPhase = .idle
    private var lastCommittedPTT: ArcPTTPresentationPhase = .idle

    public init(
        coordinator: ArcSessionCoordinator,
        directoryStore: ArcDirectoryStore,
        feedback: ArcPTTPermitFeedback = ArcNoOpPTTPermitFeedback(),
        now: @escaping () -> Date = { Date() }
    ) {
        self.coordinator = coordinator
        self.directoryStore = directoryStore
        self.feedback = feedback
        self.now = now
        coordinator.pttCommitObserver = self
    }

    public var canBeginTransmit: Bool {
        guard let channelID = directoryStore.transmitChannelID else { return false }
        return directoryStore.canTransmit(to: channelID, now: now())
    }

    public func arcPTTStateDidCommit(from previous: ArcPTTPresentationPhase, to next: ArcPTTPresentationPhase) {
        lastCommittedPTT = next
        switch next {
        case .idle:
            if fingerDown, case .granted = previous {
                phase = .expiredHold
                Task { await feedback.permitLeaseExpired() }
            } else if !fingerDown {
                phase = .idle
            } else if case .requesting = previous {
                phase = .idle
            }
        case .requesting:
            phase = .requesting
        case .granted(let grantID, _):
            let firstGrant: Bool
            if case .granted(let prevID, _) = previous, prevID == grantID {
                firstGrant = false
            } else {
                firstGrant = true
            }
            phase = .granted(grantID: grantID)
            if firstGrant {
                Task { await feedback.permitGranted() }
            }
        case .denied(let code):
            phase = .idle
            fingerDown = false
            Task {
                if code == "tx.busy" {
                    await feedback.permitBusy()
                } else {
                    await feedback.permitDenied(code: code)
                }
            }
        }
    }

    public func fingerDownBegan() async {
        fingerDown = true
        guard phase != .expiredHold else { return }
        guard case .idle = phase else { return }
        guard let channelID = directoryStore.transmitChannelID else { return }
        guard canBeginTransmit else { return }

        idempotencyCounter += 1
        let key = "hold-\(idempotencyCounter)"
        let nonce = ArcIDs.newNonce()
        let holdGenerationAtStart = coordinator.pttHoldGeneration()
        await feedback.permitRequesting()
        guard fingerDown, coordinator.pttHoldGeneration() == holdGenerationAtStart else {
            fingerDown = false
            phase = .idle
            await coordinator.cancelPTTRequest()
            return
        }
        do {
            try await coordinator.requestPTT(
                channelID: channelID,
                idempotencyKey: key,
                wireNonce: nonce
            )
        } catch {
            fingerDown = false
            phase = .idle
            await feedback.permitDenied(code: "tx.error")
        }
    }

    public func fingerDownCancelled() async {
        fingerDown = false
        await coordinator.cancelPTTRequest()
        phase = .idle
    }

    public func fingerDownEnded() async {
        fingerDown = false
        if case .idle = phase {
            await coordinator.cancelPTTRequest()
            return
        }
        switch phase {
        case .granted(let grantID):
            try? await coordinator.releasePTT(grantID: grantID, wireNonce: ArcIDs.newNonce())
            await feedback.permitReleased()
            phase = .idle
        case .requesting:
            await coordinator.cancelPTTRequest()
            phase = .idle
        case .expiredHold, .idle:
            phase = .idle
        }
    }
}