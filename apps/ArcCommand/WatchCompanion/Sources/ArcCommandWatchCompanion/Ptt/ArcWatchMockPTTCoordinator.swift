import ArcCommandSDK
import Foundation

/// In-process mock-grant hold controller for Watch PTT feasibility (#580). Uses `SimulatedCorePTTArbiter` only — no Hub WSS.
@MainActor
public final class ArcWatchMockPTTCoordinator {
  public struct Configuration: Sendable {
    public var channelID: String
    public var hubGrantSessionKey: String
    public var requestDeadlineLeadSeconds: TimeInterval

    public init(
      channelID: String,
      hubGrantSessionKey: String,
      requestDeadlineLeadSeconds: TimeInterval = 30
    ) {
      self.channelID = channelID
      self.hubGrantSessionKey = hubGrantSessionKey
      self.requestDeadlineLeadSeconds = requestDeadlineLeadSeconds
    }
  }

  private let arbiter: SimulatedCorePTTArbiter
  private let renewalCadence: TimeInterval
  private let now: () -> Date
  private var config: Configuration
  private var eligibility: ArcWatchMockPTTEligibility = .eligible
  private var fingerDown = false
  private var holdGeneration: UInt64 = 0
  private var connectionGeneration: UInt64 = 0
  private var signalingSeq = 0
  private var idempotencyCounter = 0
  private var lastRenewAttemptAt: Date?
  private var renewCount = 0

  public private(set) var phase: ArcWatchMockPTTPhase = .idle

  public init(
    arbiter: SimulatedCorePTTArbiter,
    configuration: Configuration,
    renewalCadenceSeconds: TimeInterval = ArcCommandConstants.activeTxLeaseRenewalCadenceSeconds,
    now: @escaping () -> Date = { Date() }
  ) {
    self.arbiter = arbiter
    self.config = configuration
    self.renewalCadence = renewalCadenceSeconds
    self.now = now
  }

  public var labRenewCount: Int { renewCount }

  public func setEligibility(_ next: ArcWatchMockPTTEligibility) {
    eligibility = next
    if next != .eligible {
      fenceHoldIntent()
    }
  }

  /// Hub/session identity changed (reconnect). Prior grant is not migrated.
  public func applyHubReconnect(hubGrantSessionKey: String) {
    connectionGeneration &+= 1
    config.hubGrantSessionKey = hubGrantSessionKey
    signalingSeq = 0
    eligibility = .hubReconnectRequired
    revokeLocalGrant(revokeOnCore: true)
    fenceHoldIntent()
    if fingerDown {
      phase = .interrupted
    } else {
      phase = .idle
    }
  }

  public func simulateWristDownOrSuspend() {
    eligibility = .wristDownOrSuspended
    revokeLocalGrant(revokeOnCore: true)
    fenceHoldIntent()
    phase = fingerDown ? .interrupted : .idle
  }

  public func pressBegan() {
    fingerDown = true
    guard canBeginRequest else { return }
    switch phase {
    case .idle:
      beginRequest()
    case .expiredHold, .interrupted:
      break
    case .requesting, .granted:
      break
    }
  }

  /// After reconnect or clearing suspension, operator must release and press again (#580).
  public func acknowledgeFreshPressRequired() {
    if case .hubReconnectRequired = eligibility {
      eligibility = .eligible
    }
    if case .wristDownOrSuspended = eligibility {
      eligibility = .eligible
    }
    if case .interrupted = phase, !fingerDown {
      phase = .idle
    }
    if case .expiredHold = phase, !fingerDown {
      phase = .idle
    }
  }

  public func pressCancelled() {
    fingerDown = false
    holdGeneration &+= 1
    phase = .idle
  }

  public func pressEnded() {
    fingerDown = false
    switch phase {
    case .granted(let grantID, _):
      release(grantID: grantID)
      phase = .idle
    case .requesting:
      holdGeneration &+= 1
      phase = .idle
    case .expiredHold, .interrupted, .idle:
      phase = .idle
    }
  }

  /// Deterministic renewal pump for unit tests and lab hosts (call on a 250ms timer in device lab).
  public func pumpRenewals() {
    guard fingerDown else { return }
    guard eligibility == .eligible else { return }
    guard case .granted(let grantID, let expiresAt) = phase else { return }
    let current = now()
    if current >= expiresAt {
      arbiter.expireGrants(now: current)
      phase = .expiredHold
      return
    }
    if let last = lastRenewAttemptAt,
       current.timeIntervalSince(last) < renewalCadence
    {
      return
    }
    lastRenewAttemptAt = current
    if let nextExpiry = arbiter.renew(
      grantID: grantID,
      hubGrantSessionKey: config.hubGrantSessionKey,
      acceptedAt: current
    ) {
      renewCount += 1
      phase = .granted(grantID: grantID, expiresAt: nextExpiry)
    } else {
      phase = .expiredHold
    }
  }

  public func evaluateExpiry() {
    let current = now()
    arbiter.expireGrants(now: current)
    if case .granted(_, let expiresAt) = phase, current >= expiresAt {
      phase = fingerDown ? .expiredHold : .idle
    }
  }

  private var canBeginRequest: Bool {
    switch eligibility {
    case .eligible:
      return true
    case .wristDownOrSuspended, .hubReconnectRequired, .disabled:
      return false
    }
  }

  private func beginRequest() {
    holdGeneration &+= 1
    phase = .requesting
    let current = now()
    signalingSeq += 1
    idempotencyCounter += 1
    let startedHold = holdGeneration
    let outcome = arbiter.submitRequest(
      hubGrantSessionKey: config.hubGrantSessionKey,
      channelID: config.channelID,
      idempotencyKey: "watch-hold-\(idempotencyCounter)",
      wireNonce: Self.wireNonce(),
      deadline: current.addingTimeInterval(config.requestDeadlineLeadSeconds),
      seq: signalingSeq,
      now: current
    )
    guard startedHold == holdGeneration, fingerDown, eligibility == .eligible else {
      phase = .idle
      return
    }
    switch outcome {
    case .granted(let grant):
      lastRenewAttemptAt = current
      phase = .granted(grantID: grant.grantID, expiresAt: grant.expiresAt)
    case .denied:
      phase = .idle
      fingerDown = false
    case .duplicate, .expired:
      phase = .idle
      fingerDown = false
    }
  }

  private func release(grantID: String) {
    _ = arbiter.release(grantID: grantID, hubGrantSessionKey: config.hubGrantSessionKey)
    lastRenewAttemptAt = nil
  }

  private func revokeLocalGrant(revokeOnCore: Bool) {
    if case .granted(let grantID, _) = phase, revokeOnCore {
      _ = arbiter.revokeGrant(grantID: grantID, now: now())
    }
    lastRenewAttemptAt = nil
  }

  private func fenceHoldIntent() {
    holdGeneration &+= 1
    if case .requesting = phase {
      phase = .idle
    }
  }

  private static func wireNonce() -> String {
    String(UUID().uuidString.replacingOccurrences(of: "-", with: "").prefix(16))
  }
}