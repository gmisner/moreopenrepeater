import Foundation

/// Suspends `negotiate()` at a lab gate so handshake tests can disconnect mid-await.
public final class LabGatedMediaNegotiator: ArcMediaNegotiator, @unchecked Sendable {
  public actor MediaGate {
    private var suspended = false
    private var suspendWaiters: [CheckedContinuation<Void, Never>] = []
    private var resumeContinuation: CheckedContinuation<Void, Never>?

    public var negotiationSuspended: Bool {
      suspended
    }

    public func waitUntilSuspended() async {
      if suspended { return }
      await withCheckedContinuation { suspendWaiters.append($0) }
    }

    public func suspendUntilResumed() async {
      suspended = true
      let waiters = suspendWaiters
      suspendWaiters.removeAll()
      for waiter in waiters {
        waiter.resume()
      }
      await withCheckedContinuation { resumeContinuation = $0 }
      suspended = false
    }

    public func resume() {
      resumeContinuation?.resume()
      resumeContinuation = nil
    }
  }

  private let gate: MediaGate
  private let inner = MockMediaNegotiator()

  public init(gate: MediaGate) {
    self.gate = gate
  }

  public func negotiate(
    offer: MediaOffer,
    profile: MediaProfile,
    sessionBinding: String
  ) async throws -> MockMediaNegotiationResult {
    await gate.suspendUntilResumed()
    return try await inner.negotiate(offer: offer, profile: profile, sessionBinding: sessionBinding)
  }
}