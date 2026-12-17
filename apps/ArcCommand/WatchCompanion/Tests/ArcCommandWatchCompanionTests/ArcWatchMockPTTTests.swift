import ArcCommandSDK
import Foundation
import Testing
@testable import ArcCommandWatchCompanion

private final class ManualClock: @unchecked Sendable {
  private let lock = NSLock()
  private var instant: Date

  init(start: Date) {
    instant = start
  }

  func now() -> Date {
    lock.lock()
    defer { lock.unlock() }
    return instant
  }

  func advance(_ seconds: TimeInterval) {
    lock.lock()
    defer { lock.unlock() }
    instant = instant.addingTimeInterval(seconds)
  }
}

private func parseUTC(_ raw: String) -> Date {
  let formatter = ISO8601DateFormatter()
  formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
  if let d = formatter.date(from: raw) { return d }
  formatter.formatOptions = [.withInternetDateTime]
  return formatter.date(from: raw)!
}

@Test @MainActor func mockGrantHoldRenewReleaseLabCadence() {
  let clock = ManualClock(start: parseUTC("2026-12-17T20:00:00Z"))
  let arbiter = SimulatedCorePTTArbiter(ttlSeconds: ArcCommandConstants.activeTxLeaseTTLSeconds)
  let watch = ArcWatchMockPTTCoordinator(
    arbiter: arbiter,
    configuration: .init(
      channelID: "site_27175.main",
      hubGrantSessionKey: "watch:lease-a"
    ),
    renewalCadenceSeconds: ArcCommandConstants.activeTxLeaseRenewalCadenceSeconds,
    now: { clock.now() }
  )

  watch.pressBegan()
  guard case .granted(let grantID, _) = watch.phase else {
    Issue.record("expected mock grant")
    return
  }

  clock.advance(ArcCommandConstants.activeTxLeaseRenewalCadenceSeconds)
  watch.pumpRenewals()
  #expect(watch.labRenewCount == 1)

  clock.advance(ArcCommandConstants.activeTxLeaseRenewalCadenceSeconds)
  watch.pumpRenewals()
  #expect(watch.labRenewCount == 2)

  guard case .granted(_, let renewedExpiry) = watch.phase else {
    Issue.record("expected grant after renewals")
    return
  }
  clock.advance(renewedExpiry.timeIntervalSince(clock.now()) + 0.2)
  watch.evaluateExpiry()
  #expect(watch.phase == .expiredHold)

  watch.pressEnded()
  #expect(watch.phase == .idle)
  #expect(arbiter.activeGrantSnapshot(now: clock.now()) == nil)

  watch.acknowledgeFreshPressRequired()
  watch.pressBegan()
  guard case .granted(let secondID, _) = watch.phase else {
    Issue.record("expected fresh grant after release cycle")
    return
  }
  #expect(secondID != grantID)
  watch.pressEnded()
}

@Test @MainActor func wristDownSuspendStopsRenewalsFailClosed() {
  let clock = ManualClock(start: parseUTC("2026-12-17T20:00:00Z"))
  let arbiter = SimulatedCorePTTArbiter()
  let watch = ArcWatchMockPTTCoordinator(
    arbiter: arbiter,
    configuration: .init(channelID: "site_27175.main", hubGrantSessionKey: "watch:lease-a"),
    now: { clock.now() }
  )
  watch.pressBegan()
  guard case .granted = watch.phase else {
    Issue.record("expected grant")
    return
  }
  clock.advance(ArcCommandConstants.activeTxLeaseRenewalCadenceSeconds)
  watch.pumpRenewals()
  #expect(watch.labRenewCount == 1)

  watch.simulateWristDownOrSuspend()
  #expect(watch.phase == .interrupted)

  clock.advance(ArcCommandConstants.activeTxLeaseRenewalCadenceSeconds * 4)
  let before = watch.labRenewCount
  watch.pumpRenewals()
  #expect(watch.labRenewCount == before)
  #expect(arbiter.activeGrantSnapshot(now: clock.now()) == nil)

  watch.pressEnded()
  watch.acknowledgeFreshPressRequired()
  watch.pressBegan()
  guard case .granted = watch.phase else {
    Issue.record("expected fresh grant after wrist-down cycle")
    return
  }
}

@Test @MainActor func reconnectRequiresFreshGrantNoMigration() {
  let clock = ManualClock(start: parseUTC("2026-12-17T20:00:00Z"))
  let arbiter = SimulatedCorePTTArbiter()
  let watch = ArcWatchMockPTTCoordinator(
    arbiter: arbiter,
    configuration: .init(channelID: "site_27175.main", hubGrantSessionKey: "watch:session-1"),
    now: { clock.now() }
  )
  watch.pressBegan()
  guard case .granted(let grantID, _) = watch.phase else {
    Issue.record("expected grant")
    return
  }

  watch.applyHubReconnect(hubGrantSessionKey: "watch:session-2")
  #expect(watch.phase == .interrupted)
  #expect(arbiter.activeGrantSnapshot(now: clock.now()) == nil)

  watch.pressEnded()
  watch.acknowledgeFreshPressRequired()
  watch.pressBegan()
  guard case .granted(let newID, _) = watch.phase else {
    Issue.record("expected grant on new session")
    return
  }
  #expect(newID != grantID)
  #expect(arbiter.activeGrantSnapshot(now: clock.now())?.hubGrantSessionKey == "watch:session-2")
}

@Test func watchConnectivityTransmitRelayRejected() {
  let relay: [String: Any] = [
    "kind": "tx.request",
    "channel_id": "site_27175.main",
  ]
  let violation = ArcWatchTransmitRelayPolicy.relayViolation(in: relay)
  #expect(violation == .transmitMessageKind("tx.request"))

  let relayWithGrant: [String: Any] = [
    "grant_id": "core-grant-9",
    "channel_id": "site_27175.main",
  ]
  #expect(ArcWatchTransmitRelayPolicy.relayViolation(in: relayWithGrant) == .forbiddenKey("grant_id"))

  let snapshotSafe: [String: Any] = [
    "schema": ArcWatchSnapshotConstants.schema,
    "version": ArcWatchSnapshotConstants.schemaVersion,
    "snapshot_emitted_at": "2026-12-17T20:00:00Z",
  ]
  #expect(ArcWatchTransmitRelayPolicy.relayViolation(in: snapshotSafe) == nil)
}

@Test @MainActor func disabledEligibilityFailClosed() {
  let arbiter = SimulatedCorePTTArbiter()
  let watch = ArcWatchMockPTTCoordinator(
    arbiter: arbiter,
    configuration: .init(channelID: "site_27175.main", hubGrantSessionKey: "watch:lease-a")
  )
  watch.setEligibility(.disabled)
  watch.pressBegan()
  #expect(watch.phase == .idle)
  #expect(arbiter.activeGrantSnapshot(now: Date()) == nil)
}

@Test func handsetContentionBusyWhenWatchHoldsGrant() {
  let clock = ManualClock(start: parseUTC("2026-12-17T20:00:00Z"))
  let arbiter = SimulatedCorePTTArbiter()
  let now = clock.now()
  let deadline = now.addingTimeInterval(30)

  let watchGrant = arbiter.submitRequest(
    hubGrantSessionKey: "watch:lease-a",
    channelID: "site_27175.main",
    idempotencyKey: "w1",
    wireNonce: "nonce-w1",
    deadline: deadline,
    seq: 1,
    now: now
  )
  guard case .granted = watchGrant else {
    Issue.record("watch grant expected")
    return
  }

  let handset = arbiter.submitRequest(
    hubGrantSessionKey: "handset:lease-b",
    channelID: "site_27175.main",
    idempotencyKey: "h1",
    wireNonce: "nonce-h1",
    deadline: deadline,
    seq: 1,
    now: now
  )
  guard case .denied(let code, _, let retryable) = handset else {
    Issue.record("expected handset busy")
    return
  }
  #expect(code == "tx.busy")
  #expect(retryable)
}