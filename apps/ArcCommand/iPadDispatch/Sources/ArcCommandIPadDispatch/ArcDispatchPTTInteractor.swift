import ArcCommandSDK
import Foundation

/// Hold-to-talk against Mock Hub — never shows confirmed TX before grant (#528).
@MainActor
public final class ArcDispatchPTTInteractor {
    private let coordinator: ArcSessionCoordinator
    private let directoryStore: ArcDirectoryStore
    private let sessionStore: ArcSessionStateStore
    private let now: () -> Date
    private var idempotencyCounter: Int = 0
    private var holdActive: Bool = false

    public init(
        coordinator: ArcSessionCoordinator,
        directoryStore: ArcDirectoryStore,
        sessionStore: ArcSessionStateStore,
        now: @escaping () -> Date = { Date() }
    ) {
        self.coordinator = coordinator
        self.directoryStore = directoryStore
        self.sessionStore = sessionStore
        self.now = now
    }

    public var canBeginTransmit: Bool {
        guard let channelID = directoryStore.transmitChannelID else { return false }
        return directoryStore.canTransmit(to: channelID, now: now())
    }

    public func beginHold() async {
        guard !holdActive else { return }
        guard let channelID = directoryStore.transmitChannelID else { return }
        guard canBeginTransmit else { return }
        holdActive = true
        idempotencyCounter += 1
        let key = "ipad-ptt-\(idempotencyCounter)"
        let nonce = ArcDispatchIDs.newNonce()
        do {
            try await coordinator.requestPTT(
                channelID: channelID,
                idempotencyKey: key,
                wireNonce: nonce
            )
        } catch {
            holdActive = false
            sessionStore.apply { $0.ptt = .denied(code: "tx.error") }
        }
    }

    public func endHold() async {
        holdActive = false
        guard case .granted(let grantID, _) = sessionStore.snapshot.ptt else { return }
        try? await coordinator.releasePTT(grantID: grantID, wireNonce: ArcDispatchIDs.newNonce())
    }
}

enum ArcDispatchIDs {
    static func newNonce() -> String {
        String(UUID().uuidString.replacingOccurrences(of: "-", with: "").prefix(16))
    }
}