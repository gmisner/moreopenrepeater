import Foundation

/// Lab gate: mock hub defers the initial `session.lease.grant` until `resume()`.
public actor LabHandshakeLeaseHoldGate {
    private var atHoldPoint = false
    private var leaseResumed = false
    private var holdPointWaiters: [CheckedContinuation<Void, Never>] = []
    private var resumeWaiters: [CheckedContinuation<Void, Never>] = []

    public init() {}

    public var holdPointReached: Bool {
        atHoldPoint
    }

    public func waitUntilHoldPoint() async {
        if atHoldPoint { return }
        await withCheckedContinuation { holdPointWaiters.append($0) }
    }

    /// Hub called after welcome (and optional stale lease) when the grant is intentionally deferred.
    public func signalHoldPointReached() {
        atHoldPoint = true
        let waiters = holdPointWaiters
        holdPointWaiters.removeAll()
        for waiter in waiters {
            waiter.resume()
        }
    }

    public func waitUntilResumed() async {
        if leaseResumed { return }
        await withCheckedContinuation { resumeWaiters.append($0) }
    }

    public func resume() {
        leaseResumed = true
        let waiters = resumeWaiters
        resumeWaiters.removeAll()
        for waiter in waiters {
            waiter.resume()
        }
    }

    public func consumeResumedIfNeeded() -> Bool {
        guard leaseResumed else { return false }
        leaseResumed = false
        return true
    }
}