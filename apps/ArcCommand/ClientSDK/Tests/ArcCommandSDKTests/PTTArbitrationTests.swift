import Foundation
import Testing
@testable import ArcCommandSDK

private final class TestPTTFeedback: ArcPTTPermitFeedback, @unchecked Sendable {
    var grantedCount = 0
    var expiredCount = 0
    var deniedCount = 0

    func permitRequesting() async {}
    func permitGranted() async { grantedCount += 1 }
    func permitDenied(code: String) async { deniedCount += 1 }
    func permitBusy() async {}
    func permitReleased() async {}
    func permitLeaseExpired() async { expiredCount += 1 }
}

@Test func coreArbiterBusyOnSecondClient() {
    let arbiter = SimulatedCorePTTArbiter()
    let now = ArcCommandDates.parse("2026-12-14T20:01:00Z")!
    let deadline = now.addingTimeInterval(30)
    let first = arbiter.submitRequest(
        hubGrantSessionKey: "lease:affinity-a",
        channelID: "site_27175.main",
        idempotencyKey: "k1",
        wireNonce: "nonce-a",
        deadline: deadline,
        seq: 1,
        now: now
    )
    guard case .granted = first else {
        Issue.record("expected first grant")
        return
    }
    let second = arbiter.submitRequest(
        hubGrantSessionKey: "lease:affinity-b",
        channelID: "site_27175.main",
        idempotencyKey: "k2",
        wireNonce: "nonce-b",
        deadline: deadline,
        seq: 1,
        now: now
    )
    guard case .denied(let code, _, let retryable) = second else {
        Issue.record("expected busy deny")
        return
    }
    #expect(code == "tx.busy")
    #expect(retryable)
}

@Test func coreArbiterDuplicateIdempotencyScopedPerHubSession() {
    let arbiter = SimulatedCorePTTArbiter()
    let now = ArcCommandDates.parse("2026-12-14T20:01:00Z")!
    let deadline = now.addingTimeInterval(30)
    let first = arbiter.submitRequest(
        hubGrantSessionKey: "lease-a:aff",
        channelID: "site_27175.main",
        idempotencyKey: "same-key",
        wireNonce: "nonce-1",
        deadline: deadline,
        seq: 1,
        now: now
    )
    guard case .granted(let g) = first else { Issue.record("expected grant"); return }
    _ = arbiter.release(grantID: g.grantID, hubGrantSessionKey: "lease-a:aff")
    let dup = arbiter.submitRequest(
        hubGrantSessionKey: "lease-a:aff",
        channelID: "site_27175.main",
        idempotencyKey: "same-key",
        wireNonce: "nonce-2",
        deadline: deadline,
        seq: 2,
        now: now
    )
    #expect(dup == .duplicate)
    let otherSession = arbiter.submitRequest(
        hubGrantSessionKey: "lease-b:aff",
        channelID: "site_27175.main",
        idempotencyKey: "same-key",
        wireNonce: "nonce-3",
        deadline: deadline,
        seq: 1,
        now: now
    )
    if case .granted = otherSession {
        // distinct Hub session binding allows the same idempotency key string
    } else {
        Issue.record("idempotency keys must not collide across Hub session bindings")
    }
}

@Test @MainActor func holdTouchCancelBeforeGrant() async throws {
    let lab = try await connectedLab(sessionTokenScopes: [.monitor, .directoryRead, .pttRequest])
    _ = lab.directoryStore.setTransmitDestination("site_27175.main", now: lab.now())
    let feedback = TestPTTFeedback()
    let hold = ArcPTTHoldController(
        coordinator: lab.coordinator,
        directoryStore: lab.directoryStore,
        feedback: feedback,
        now: lab.now
    )
    await hold.fingerDownBegan()
    #expect(lab.store.snapshot.ptt == .requesting)
    await hold.fingerDownCancelled()
    #expect(lab.store.snapshot.ptt == .idle)
    #expect(feedback.grantedCount == 0)
}

@Test @MainActor func lateGrantAfterTouchCancelStaysIdle() async throws {
    let lab = try await connectedLab(sessionTokenScopes: [.monitor, .directoryRead, .pttRequest])
    _ = lab.directoryStore.setTransmitDestination("site_27175.main", now: lab.now())
    let feedback = TestPTTFeedback()
    let hold = ArcPTTHoldController(
        coordinator: lab.coordinator,
        directoryStore: lab.directoryStore,
        feedback: feedback,
        now: lab.now
    )
    await hold.fingerDownBegan()
    #expect(lab.store.snapshot.ptt == .requesting)
    await hold.fingerDownCancelled()
    try await LabSignalingTestPump.step(hub: lab.hub, coordinator: lab.coordinator, now: lab.now())
    #expect(lab.store.snapshot.ptt == .idle)
    #expect(hold.phase == .idle)
    #expect(feedback.grantedCount == 0)
}

@Test @MainActor func twoSuccessiveHoldsInOneSession() async throws {
    let lab = try await connectedLab(sessionTokenScopes: [.monitor, .directoryRead, .pttRequest])
    _ = lab.directoryStore.setTransmitDestination("site_27175.main", now: lab.now())
    let hold = ArcPTTHoldController(
        coordinator: lab.coordinator,
        directoryStore: lab.directoryStore,
        now: lab.now
    )
    await hold.fingerDownBegan()
    try await pumpUntilGranted(lab)
    await hold.fingerDownEnded()
    try await pumpUntilReleased(lab)
    await hold.fingerDownBegan()
    try await pumpUntilGranted(lab)
    if case .granted = lab.store.snapshot.ptt {} else {
        Issue.record("second hold should grant (no tx.sequence_stale)")
    }
}

@Test func codecRejectsLabRenewResultWireKind() throws {
    let json = """
    {"kind":"tx.lease.renew.result.lab","header":{"schema_version":1,"message_id":"lab0001","emitted_at":"2026-12-14T20:00:00Z","boot_id":"boot","seq":1,"source":{"module":"x","version":"0"}},"grant_id":"g1","lease_token":"t1","accepted_at":"2026-12-14T20:00:00Z","tx_lease_expires_at":"2026-12-14T20:00:01Z"}
    """
    do {
        _ = try ArcCommandMessageCodec.parse(data: Data(json.utf8))
        Issue.record("expected unsupported kind")
    } catch ArcCommandCodecError.unsupportedKind(let kind) {
        #expect(kind == "tx.lease.renew.result.lab")
    } catch {
        Issue.record("unexpected error: \(error)")
    }
}

@Test @MainActor func sustainedHoldSurvivesPastFirstTTLWithRenewPump() async throws {
    let clock = ManualTestClock(start: ArcCommandDates.parse("2026-12-14T20:01:00Z")!)
    let lab = try await connectedLab(
        sessionTokenScopes: [.monitor, .directoryRead, .pttRequest],
        now: clock.nowFn(),
        automaticTransmitRenewals: false,
        scheduleDelay: { _ in },
        deferTransmitLeaseExpiryToManualEvaluation: true
    )
    _ = lab.directoryStore.setTransmitDestination("site_27175.main", now: lab.now())
    try await lab.coordinator.requestPTT(
        channelID: "site_27175.main",
        idempotencyKey: "sustain",
        wireNonce: "nonce-sustain"
    )
    try await LabSignalingTestPump.step(hub: lab.hub, coordinator: lab.coordinator, now: lab.now())
    guard case .granted(let grantID, let initialExpiry) = lab.store.snapshot.ptt else {
        Issue.record("expected initial grant")
        return
    }
    let firstTTLBoundary = initialExpiry
    clock.advance(ArcCommandConstants.activeTxLeaseRenewalCadenceSeconds)
    try await lab.coordinator.labSendTransmitLeaseRenew(grantID: grantID)
    try await LabSignalingTestPump.step(hub: lab.hub, coordinator: lab.coordinator, now: lab.now())
    #expect(lab.coordinator.labRenewConfirmationsApplied == 1)
    clock.advance(firstTTLBoundary.timeIntervalSince(lab.now()) + 0.05)
    await lab.coordinator.evaluateTransmitLeaseExpiryNow()
    if case .granted = lab.store.snapshot.ptt {
        // typed lab confirmation extended expiry past the first TTL boundary
    } else {
        Issue.record("expected grant to remain alive past first TTL with typed renew confirmation")
    }
}

@Test @MainActor func touchUpDroppedReleaseStopsRenewals() async throws {
    let clock = ManualTestClock(start: ArcCommandDates.parse("2026-12-14T20:01:00Z")!)
    let lab = try await connectedLab(
        sessionTokenScopes: [.monitor, .directoryRead, .pttRequest],
        now: clock.nowFn(),
        scheduleDelay: { _ in }
    )
    _ = lab.directoryStore.setTransmitDestination("site_27175.main", now: lab.now())
    try await lab.coordinator.requestPTT(
        channelID: "site_27175.main",
        idempotencyKey: "drop-rel",
        wireNonce: "nonce-drop-rel"
    )
    try await LabSignalingTestPump.step(hub: lab.hub, coordinator: lab.coordinator, now: lab.now())
    guard case .granted(let grantID, _) = lab.store.snapshot.ptt else {
        Issue.record("expected grant")
        return
    }
    try await lab.coordinator.touchUpReleasePTT(grantID: grantID, wireNonce: ArcIDs.newNonce())
    #expect(lab.store.snapshot.ptt == .idle)
    clock.advance(ArcCommandConstants.activeTxLeaseRenewalCadenceSeconds)
    try await lab.coordinator.labSendTransmitLeaseRenew(grantID: grantID)
    #expect(lab.coordinator.labRenewConfirmationsApplied == 0)
}

@Test(.timeLimit(.minutes(1))) @MainActor func cancelDuringSuspendedFeedbackSkipsRequest() async throws {
    let lab = try await connectedLab(sessionTokenScopes: [.monitor, .directoryRead, .pttRequest])
    _ = lab.directoryStore.setTransmitDestination("site_27175.main", now: lab.now())
    let gate = SuspendedFeedbackGate()
    let hold = ArcPTTHoldController(
        coordinator: lab.coordinator,
        directoryStore: lab.directoryStore,
        feedback: gate,
        now: lab.now
    )
    let began = Task { await hold.fingerDownBegan() }
    await gate.waitUntilSuspended()
    await hold.fingerDownCancelled()
    await gate.resume()
    await began.value
    #expect(lab.store.snapshot.ptt == .idle)
}

@Test(.timeLimit(.minutes(1))) @MainActor func endedDuringSuspendedFeedbackSkipsRequest() async throws {
    let lab = try await connectedLab(sessionTokenScopes: [.monitor, .directoryRead, .pttRequest])
    _ = lab.directoryStore.setTransmitDestination("site_27175.main", now: lab.now())
    let gate = SuspendedFeedbackGate()
    let hold = ArcPTTHoldController(
        coordinator: lab.coordinator,
        directoryStore: lab.directoryStore,
        feedback: gate,
        now: lab.now
    )
    let began = Task { await hold.fingerDownBegan() }
    await gate.waitUntilSuspended()
    await hold.fingerDownEnded()
    await gate.resume()
    await began.value
    #expect(lab.store.snapshot.ptt == .idle)
}

@Test @MainActor func replayedDuplicateRenewalRejected() async throws {
    let lab = try await connectedLab(
        sessionTokenScopes: [.monitor, .directoryRead, .pttRequest],
        automaticTransmitRenewals: false
    )
    _ = lab.directoryStore.setTransmitDestination("site_27175.main", now: lab.now())
    try await lab.coordinator.requestPTT(
        channelID: "site_27175.main",
        idempotencyKey: "renew-dup",
        wireNonce: "nonce-renew-dup"
    )
    try await LabSignalingTestPump.step(hub: lab.hub, coordinator: lab.coordinator, now: lab.now())
    guard case .granted(let grantID, let expires) = lab.store.snapshot.ptt else { return }
    try await lab.coordinator.labSendTransmitLeaseRenew(grantID: grantID)
    guard let requestMessageID = lab.coordinator.testPendingRenewMessageID else {
        Issue.record("expected pending renew")
        return
    }
    let confirmation = ArcLabLeaseRenewalConfirmation(
        requestMessageID: requestMessageID,
        grantID: grantID,
        leaseToken: lab.store.snapshot.sessionLeaseToken!,
        acceptedAt: lab.now(),
        txLeaseExpiresAt: expires.addingTimeInterval(ArcCommandConstants.activeTxLeaseTTLSeconds)
    )
    await lab.coordinator.confirmLabLeaseRenewal(confirmation)
    #expect(lab.coordinator.labRenewConfirmationsApplied == 1)
    await lab.coordinator.confirmLabLeaseRenewal(confirmation)
    #expect(lab.coordinator.labRenewConfirmationsApplied == 1)
}

@Test @MainActor func unrelatedDecisionIgnoredDuringGrant() async throws {
    let lab = try await connectedLab(sessionTokenScopes: [.monitor, .directoryRead, .pttRequest])
    _ = lab.directoryStore.setTransmitDestination("site_27175.main", now: lab.now())
    try await lab.coordinator.requestPTT(
        channelID: "site_27175.main",
        idempotencyKey: "unrelated",
        wireNonce: "nonce-unrelated"
    )
    try await LabSignalingTestPump.step(hub: lab.hub, coordinator: lab.coordinator, now: lab.now())
    let unrelated = TxDecision(
        kind: TxDecision.kind,
        header: MessageHeader(
            schemaVersion: ArcCommandConstants.schemaVersion,
            messageID: "txdec-unrelated",
            emittedAt: lab.now(),
            bootID: "boot",
            seq: 99,
            source: MessageSource(module: "test", version: "0"),
            requestID: "wrong-request-id"
        ),
        status: .denied,
        grantID: nil,
        txLeaseExpiresAt: nil,
        txLeaseRenewalSeconds: nil,
        error: StructuredError(code: "tx.denied", message: "late")
    )
    try await lab.coordinator.ingestDataForTest(try ArcCommandMessageCodec.encode(.txDecision(unrelated)))
    try await LabSignalingTestPump.step(hub: lab.hub, coordinator: lab.coordinator, now: lab.now())
    if case .granted = lab.store.snapshot.ptt {} else {
        Issue.record("unrelated denial must not clear active grant")
    }
}

@Test @MainActor func duplicateOriginalGrantAfterSuccessfulRenewIsNoOp() async throws {
    let clock = ManualTestClock(start: ArcCommandDates.parse("2026-12-14T20:01:00Z")!)
    let lab = try await connectedLab(
        sessionTokenScopes: [.monitor, .directoryRead, .pttRequest],
        now: clock.nowFn(),
        automaticTransmitRenewals: false,
        scheduleDelay: { _ in }
    )
    _ = lab.directoryStore.setTransmitDestination("site_27175.main", now: lab.now())
    try await lab.coordinator.requestPTT(
        channelID: "site_27175.main",
        idempotencyKey: "dup-after-renew",
        wireNonce: "nonce-dup-after-renew"
    )
    try await LabSignalingTestPump.step(hub: lab.hub, coordinator: lab.coordinator, now: lab.now())
    guard case .granted(let grantID, _) = lab.store.snapshot.ptt,
          let originalRequestID = lab.coordinator.testAdoptedGrantRequestMessageID,
          let originalExpires = lab.coordinator.testAdoptedGrantExpiresAt
    else {
        Issue.record("expected initial grant metadata")
        return
    }
    clock.advance(ArcCommandConstants.txLeaseRenewSenderFreshnessSeconds + 0.01)
    try await lab.coordinator.labSendTransmitLeaseRenew(grantID: grantID)
    try await LabSignalingTestPump.step(hub: lab.hub, coordinator: lab.coordinator, now: lab.now())
    #expect(lab.coordinator.labRenewConfirmationsApplied == 1)
    guard case .granted(_, let expiresAfterRenew) = lab.store.snapshot.ptt else {
        Issue.record("expected grant after renew")
        return
    }
    #expect(expiresAfterRenew > originalExpires)
    let replayOriginalGrant = TxDecision(
        kind: TxDecision.kind,
        header: MessageHeader(
            schemaVersion: ArcCommandConstants.schemaVersion,
            messageID: "txdec-replay-original",
            emittedAt: lab.now(),
            bootID: lab.coordinator.configuration.sessionBootID,
            seq: 99,
            source: MessageSource(module: "test", version: "0"),
            requestID: originalRequestID
        ),
        status: .granted,
        grantID: grantID,
        txLeaseExpiresAt: originalExpires,
        txLeaseRenewalSeconds: ArcCommandConstants.activeTxLeaseRenewalCadenceSeconds,
        error: nil
    )
    try await lab.coordinator.ingestDataForTest(try ArcCommandMessageCodec.encode(.txDecision(replayOriginalGrant)))
    if case .granted(let g2, let e2) = lab.store.snapshot.ptt {
        #expect(g2 == grantID)
        #expect(e2 == expiresAfterRenew)
    } else {
        Issue.record("replay of original grant must be a no-op after renew")
    }
}

@Test(.timeLimit(.minutes(1))) @MainActor func renewAcceptsTimelyRenewWithinSenderFreshnessWindow() async throws {
    let clock = ManualTestClock(start: ArcCommandDates.parse("2026-12-14T20:01:00Z")!)
    let lab = try await connectedLab(
        sessionTokenScopes: [.monitor, .directoryRead, .pttRequest],
        now: clock.nowFn(),
        automaticTransmitRenewals: false,
        scheduleDelay: { _ in }
    )
    _ = lab.directoryStore.setTransmitDestination("site_27175.main", now: lab.now())
    try await lab.coordinator.requestPTT(
        channelID: "site_27175.main",
        idempotencyKey: "renew-fresh",
        wireNonce: "nonce-renew-fresh"
    )
    try await LabSignalingTestPump.step(hub: lab.hub, coordinator: lab.coordinator, now: lab.now())
    guard case .granted(let grantID, _) = lab.store.snapshot.ptt else { return }
    clock.advance(0.01)
    try await lab.coordinator.labSendTransmitLeaseRenew(grantID: grantID)
    try await LabSignalingTestPump.step(hub: lab.hub, coordinator: lab.coordinator, now: lab.now())
    #expect(lab.coordinator.labRenewConfirmationsApplied == 1)
    #expect(lab.hub.renewConfirmationsSent == 1)
}

@Test(.timeLimit(.minutes(1))) @MainActor func renewRejectsFutureDatedRenewalByHeaderEmittedAt() async throws {
    let clock = ManualTestClock(start: ArcCommandDates.parse("2026-12-14T20:01:00Z")!)
    let lab = try await connectedLab(
        sessionTokenScopes: [.monitor, .directoryRead, .pttRequest],
        now: clock.nowFn(),
        automaticTransmitRenewals: false,
        scheduleDelay: { _ in }
    )
    _ = lab.directoryStore.setTransmitDestination("site_27175.main", now: lab.now())
    try await lab.coordinator.requestPTT(
        channelID: "site_27175.main",
        idempotencyKey: "renew-future",
        wireNonce: "nonce-renew-future"
    )
    try await LabSignalingTestPump.step(hub: lab.hub, coordinator: lab.coordinator, now: lab.now())
    guard case .granted(let grantID, let deadlineBefore) = lab.store.snapshot.ptt else { return }
    clock.advance(0.2)
    try await lab.coordinator.labSendTransmitLeaseRenew(grantID: grantID)
    try await LabSignalingTestPump.step(
        hub: lab.hub,
        coordinator: lab.coordinator,
        now: lab.now().addingTimeInterval(-0.1)
    )
    #expect(lab.coordinator.labRenewConfirmationsApplied == 0)
    #expect(lab.hub.renewConfirmationsSent == 0)
    if case .granted(_, let deadlineAfter) = lab.store.snapshot.ptt {
        #expect(deadlineAfter == deadlineBefore)
    } else {
        Issue.record("grant should remain with original deadline")
    }
}

@Test(.timeLimit(.minutes(1))) @MainActor func renewRejectsAgedRenewalByHeaderEmittedAt() async throws {
    let clock = ManualTestClock(start: ArcCommandDates.parse("2026-12-14T20:01:00Z")!)
    let lab = try await connectedLab(
        sessionTokenScopes: [.monitor, .directoryRead, .pttRequest],
        now: clock.nowFn(),
        automaticTransmitRenewals: false,
        scheduleDelay: { _ in }
    )
    _ = lab.directoryStore.setTransmitDestination("site_27175.main", now: lab.now())
    try await lab.coordinator.requestPTT(
        channelID: "site_27175.main",
        idempotencyKey: "renew-aged",
        wireNonce: "nonce-renew-aged"
    )
    try await LabSignalingTestPump.step(hub: lab.hub, coordinator: lab.coordinator, now: lab.now())
    guard case .granted(let grantID, let deadlineBefore) = lab.store.snapshot.ptt else { return }
    clock.advance(0.1)
    try await lab.coordinator.labSendTransmitLeaseRenew(grantID: grantID)
    clock.advance(0.1)
    try await LabSignalingTestPump.step(hub: lab.hub, coordinator: lab.coordinator, now: lab.now())
    #expect(lab.coordinator.labRenewConfirmationsApplied == 0)
    if case .granted(_, let deadlineAfter) = lab.store.snapshot.ptt {
        #expect(deadlineAfter == deadlineBefore)
    } else {
        Issue.record("grant should remain with original deadline")
    }
}

@Test(.timeLimit(.minutes(1))) @MainActor func renewRejectsCataloguedDestinationInUnknownState() async throws {
    let clock = ManualTestClock(start: ArcCommandDates.parse("2026-12-14T20:01:00Z")!)
    let lab = try await connectedLab(
        sessionTokenScopes: [.monitor, .directoryRead, .pttRequest],
        now: clock.nowFn(),
        automaticTransmitRenewals: false,
        scheduleDelay: { _ in }
    )
    _ = lab.directoryStore.setTransmitDestination("site_27175.main", now: lab.now())
    try await lab.coordinator.requestPTT(
        channelID: "site_27175.main",
        idempotencyKey: "renew-unknown-state",
        wireNonce: "nonce-renew-unknown-state"
    )
    try await LabSignalingTestPump.step(hub: lab.hub, coordinator: lab.coordinator, now: lab.now())
    guard case .granted(let grantID, let deadlineBefore) = lab.store.snapshot.ptt else { return }
    clock.advance(ArcCommandConstants.txLeaseRenewSenderFreshnessSeconds + 0.01)
    lab.hub.setChannelState("site_27175.main", .unknown)
    try await lab.coordinator.labSendTransmitLeaseRenew(grantID: grantID)
    try await LabSignalingTestPump.step(hub: lab.hub, coordinator: lab.coordinator, now: lab.now())
    #expect(lab.coordinator.labRenewConfirmationsApplied == 0)
    if case .granted(_, let deadlineAfter) = lab.store.snapshot.ptt {
        #expect(deadlineAfter == deadlineBefore)
    } else {
        Issue.record("grant should remain with original deadline")
    }
}

@Test @MainActor func renewRejectsUnknownDestinationChannel() async throws {
    let clock = ManualTestClock(start: ArcCommandDates.parse("2026-12-14T20:01:00Z")!)
    let lab = try await connectedLab(
        sessionTokenScopes: [.monitor, .directoryRead, .pttRequest],
        now: clock.nowFn(),
        automaticTransmitRenewals: false,
        scheduleDelay: { _ in }
    )
    _ = lab.directoryStore.setTransmitDestination("site_27175.main", now: lab.now())
    try await lab.coordinator.requestPTT(
        channelID: "site_27175.main",
        idempotencyKey: "renew-unknown-dest",
        wireNonce: "nonce-renew-unknown"
    )
    try await LabSignalingTestPump.step(hub: lab.hub, coordinator: lab.coordinator, now: lab.now())
    guard case .granted(let grantID, _) = lab.store.snapshot.ptt else { return }
    lab.hub.updateCatalog([])
    clock.advance(ArcCommandConstants.txLeaseRenewSenderFreshnessSeconds + 0.01)
    try await lab.coordinator.labSendTransmitLeaseRenew(grantID: grantID)
    try await LabSignalingTestPump.step(hub: lab.hub, coordinator: lab.coordinator, now: lab.now())
    #expect(lab.coordinator.labRenewConfirmationsApplied == 0)
}

@Test @MainActor func renewRejectsDegradedDestinationWithoutEstablishedReadiness() async throws {
    let clock = ManualTestClock(start: ArcCommandDates.parse("2026-12-14T20:01:00Z")!)
    let lab = try await connectedLab(
        sessionTokenScopes: [.monitor, .directoryRead, .pttRequest],
        now: clock.nowFn(),
        automaticTransmitRenewals: false,
        scheduleDelay: { _ in }
    )
    _ = lab.directoryStore.setTransmitDestination("site_27175.main", now: lab.now())
    try await lab.coordinator.requestPTT(
        channelID: "site_27175.main",
        idempotencyKey: "renew-degraded",
        wireNonce: "nonce-renew-degraded"
    )
    try await LabSignalingTestPump.step(hub: lab.hub, coordinator: lab.coordinator, now: lab.now())
    guard case .granted(let grantID, _) = lab.store.snapshot.ptt else { return }
    lab.hub.labClearEstablishedTransmitReadiness(channelID: "site_27175.main")
    lab.hub.setChannelState("site_27175.main", .degraded)
    clock.advance(ArcCommandConstants.txLeaseRenewSenderFreshnessSeconds + 0.01)
    try await lab.coordinator.labSendTransmitLeaseRenew(grantID: grantID)
    try await LabSignalingTestPump.step(hub: lab.hub, coordinator: lab.coordinator, now: lab.now())
    #expect(lab.coordinator.labRenewConfirmationsApplied == 0)
}

@Test @MainActor func renewStopsWhenEligibilityLostMidHold() async throws {
    let clock = ManualTestClock(start: ArcCommandDates.parse("2026-12-14T20:01:00Z")!)
    let lab = try await connectedLab(
        sessionTokenScopes: [.monitor, .directoryRead, .pttRequest],
        now: clock.nowFn(),
        automaticTransmitRenewals: false,
        scheduleDelay: { _ in }
    )
    _ = lab.directoryStore.setTransmitDestination("site_27175.main", now: lab.now())
    try await lab.coordinator.requestPTT(
        channelID: "site_27175.main",
        idempotencyKey: "renew-eligibility-lost",
        wireNonce: "nonce-eligibility-lost"
    )
    try await LabSignalingTestPump.step(hub: lab.hub, coordinator: lab.coordinator, now: lab.now())
    guard case .granted(let grantID, _) = lab.store.snapshot.ptt else { return }
    clock.advance(ArcCommandConstants.txLeaseRenewSenderFreshnessSeconds + 0.01)
    try await lab.coordinator.labSendTransmitLeaseRenew(grantID: grantID)
    try await LabSignalingTestPump.step(hub: lab.hub, coordinator: lab.coordinator, now: lab.now())
    #expect(lab.coordinator.labRenewConfirmationsApplied == 1)
    lab.hub.setChannelState("site_27175.main", .stale)
    clock.advance(ArcCommandConstants.activeTxLeaseRenewalCadenceSeconds)
    try await lab.coordinator.labSendTransmitLeaseRenew(grantID: grantID)
    try await LabSignalingTestPump.step(hub: lab.hub, coordinator: lab.coordinator, now: lab.now())
    #expect(lab.coordinator.labRenewConfirmationsApplied == 1)
}

@Test @MainActor func delayedDenialDoesNotClearNewHold() async throws {
    let lab = try await connectedLab(sessionTokenScopes: [.monitor, .directoryRead, .pttRequest])
    _ = lab.directoryStore.setTransmitDestination("site_27175.main", now: lab.now())
    try await lab.coordinator.requestPTT(
        channelID: "site_27175.main",
        idempotencyKey: "hold-a",
        wireNonce: "nonce-hold-a"
    )
    await lab.coordinator.cancelPTTRequest()
    guard let staleRequestID = lab.coordinator.testFencedTxRequestMessageIDs.first else {
        Issue.record("expected fenced first request")
        return
    }
    try await lab.coordinator.requestPTT(
        channelID: "site_27175.main",
        idempotencyKey: "hold-b",
        wireNonce: "nonce-hold-b"
    )
    #expect(lab.store.snapshot.ptt == .requesting)
    let staleDeny = TxDecision(
        kind: TxDecision.kind,
        header: MessageHeader(
            schemaVersion: ArcCommandConstants.schemaVersion,
            messageID: "txdec-stale",
            emittedAt: lab.now(),
            bootID: "boot",
            seq: 100,
            source: MessageSource(module: "test", version: "0"),
            requestID: staleRequestID
        ),
        status: .denied,
        grantID: nil,
        txLeaseExpiresAt: nil,
        txLeaseRenewalSeconds: nil,
        error: StructuredError(code: "tx.denied", message: "stale")
    )
    try await lab.coordinator.ingestDataForTest(try ArcCommandMessageCodec.encode(.txDecision(staleDeny)))
    #expect(lab.store.snapshot.ptt == .requesting)
}

@Test @MainActor func leaseExpiryWithoutResumeOnContinuedHold() async throws {
    let clock = ManualTestClock(start: ArcCommandDates.parse("2026-12-14T20:01:00Z")!)
    let lab = try await connectedLab(
        sessionTokenScopes: [.monitor, .directoryRead, .pttRequest],
        now: clock.nowFn(),
        automaticTransmitRenewals: false,
        scheduleDelay: { _ in },
        deferTransmitLeaseExpiryToManualEvaluation: true
    )
    _ = lab.directoryStore.setTransmitDestination("site_27175.main", now: lab.now())
    let feedback = TestPTTFeedback()
    let hold = ArcPTTHoldController(
        coordinator: lab.coordinator,
        directoryStore: lab.directoryStore,
        feedback: feedback,
        now: lab.now
    )
    await hold.fingerDownBegan()
    try await pumpUntilGranted(lab)
    clock.advance(ArcCommandConstants.activeTxLeaseTTLSeconds + 0.05)
    await lab.coordinator.evaluateTransmitLeaseExpiryNow()
    for _ in 0..<256 {
        if lab.store.snapshot.ptt == .idle, hold.phase == .expiredHold, feedback.expiredCount == 1 {
            break
        }
        await Task.yield()
    }
    #expect(lab.store.snapshot.ptt == .idle)
    #expect(hold.phase == .expiredHold)
    #expect(feedback.expiredCount == 1)
    await hold.fingerDownEnded()
    #expect(lab.store.snapshot.ptt == .idle)
}

@Test @MainActor func revocationMidTransmitClearsGrant() async throws {
    let lab = try await connectedLab(sessionTokenScopes: [.monitor, .directoryRead, .pttRequest])
    _ = lab.directoryStore.setTransmitDestination("site_27175.main", now: lab.now())
    let hold = ArcPTTHoldController(
        coordinator: lab.coordinator,
        directoryStore: lab.directoryStore,
        now: lab.now
    )
    await hold.fingerDownBegan()
    try await pumpUntilGranted(lab)
    try await lab.hub.revokeActiveTransmitGrant(now: lab.now())
    try await LabSignalingTestPump.step(hub: lab.hub, coordinator: lab.coordinator, now: lab.now())
    #expect(lab.store.snapshot.ptt == .idle)
}

@Test @MainActor func disconnectDuringGrantClearsPtt() async throws {
    let lab = try await connectedLab(sessionTokenScopes: [.monitor, .directoryRead, .pttRequest])
    _ = lab.directoryStore.setTransmitDestination("site_27175.main", now: lab.now())
    try await lab.coordinator.requestPTT(
        channelID: "site_27175.main",
        idempotencyKey: "disc-ptt",
        wireNonce: "nonce-disc"
    )
    try await LabSignalingTestPump.step(hub: lab.hub, coordinator: lab.coordinator, now: lab.now())
    #expect(lab.store.snapshot.ptt != .idle)
    await lab.coordinator.disconnect()
    #expect(lab.store.snapshot.ptt == .idle)
}

@Test @MainActor func staleDecisionAfterReconnectIsIgnored() async throws {
    let lab = try await connectedLab(sessionTokenScopes: [.monitor, .directoryRead, .pttRequest])
    _ = lab.directoryStore.setTransmitDestination("site_27175.main", now: lab.now())
    try await lab.coordinator.requestPTT(
        channelID: "site_27175.main",
        idempotencyKey: "stale-reconnect",
        wireNonce: "nonce-reconnect-stale"
    )
    await lab.coordinator.cancelPTTRequest()
    let affinity = lab.store.snapshot.sessionAffinityID
    let coordinator = lab.coordinator
    let hub = lab.hub
    let nowFn = lab.now
    let store = lab.store
    try await LabSignalingTestPump.reconnectSession(
        hub: hub,
        coordinator: coordinator,
        store: store,
        directoryStore: lab.directoryStore,
        sessionAffinityHint: affinity,
        now: nowFn()
    )
    #expect(lab.store.snapshot.ptt == .idle)
}

@Test @MainActor func twoHubClientsContention() async throws {
    let welcomeData = try loadPTTFixture("arc_command_hub_welcome.json")
    guard case .hubWelcome(let template) = try ArcCommandMessageCodec.parse(data: welcomeData) else { return }
    let sharedArbiter = SimulatedCorePTTArbiter()
    let contractNow = ArcCommandDates.parse("2026-12-14T20:01:00Z")!
    let hubA = MockArcCommandHub(
        welcomeTemplate: template,
        initialChannelStates: ["site_27175.main": .online],
        sessionGrantScopes: [.monitor, .directoryRead, .pttRequest],
        coreArbiter: sharedArbiter
    )
    let hubB = MockArcCommandHub(
        welcomeTemplate: template,
        initialChannelStates: ["site_27175.main": .online],
        sessionGrantScopes: [.monitor, .directoryRead, .pttRequest],
        coreArbiter: sharedArbiter
    )
    let nowFn: @Sendable () -> Date = { contractNow }
    let clientA = makeCoordinator(
        hub: hubA,
        template: template,
        boot: "bootaaaaaaaaaaaaaaaaaaaaaaaaaaa1",
        now: nowFn,
        automaticTransmitRenewals: false
    )
    let clientB = makeCoordinator(
        hub: hubB,
        template: template,
        boot: "bootbbbbbbbbbbbbbbbbbbbbbbbbbbb2",
        now: nowFn,
        automaticTransmitRenewals: false
    )
    hubA.labLeaseRenewalConfirming = clientA.coordinator
    hubB.labLeaseRenewalConfirming = clientB.coordinator
    try await LabSignalingTestPump.connectSession(
        hub: hubA,
        coordinator: clientA.coordinator,
        store: clientA.store,
        directoryStore: clientA.directoryStore,
        now: contractNow
    )
    try await LabSignalingTestPump.connectSession(
        hub: hubB,
        coordinator: clientB.coordinator,
        store: clientB.store,
        directoryStore: clientB.directoryStore,
        now: contractNow
    )
    _ = clientA.directoryStore.setTransmitDestination("site_27175.main", now: contractNow)
    _ = clientB.directoryStore.setTransmitDestination("site_27175.main", now: contractNow)
    try await clientA.coordinator.requestPTT(
        channelID: "site_27175.main",
        idempotencyKey: "client-a",
        wireNonce: "nonce-a-contend"
    )
    try await LabSignalingTestPump.pumpUntil(hub: hubA, coordinator: clientA.coordinator, now: contractNow) {
        if case .granted = clientA.store.snapshot.ptt { return true }
        return false
    }
    try await clientB.coordinator.requestPTT(
        channelID: "site_27175.main",
        idempotencyKey: "client-b",
        wireNonce: "nonce-b-contend"
    )
    try await LabSignalingTestPump.pumpUntil(hub: hubB, coordinator: clientB.coordinator, now: contractNow) {
        if case .denied = clientB.store.snapshot.ptt { return true }
        if case .granted = clientB.store.snapshot.ptt { return true }
        return false
    }
    if case .granted = clientA.store.snapshot.ptt {} else {
        Issue.record("client A should be granted")
    }
    if case .denied(let code) = clientB.store.snapshot.ptt {
        #expect(code == "tx.busy")
    } else {
        Issue.record("client B should be denied busy")
    }
}

@Test @MainActor func staleDestinationDenied() async throws {
    let lab = try await connectedLab(
        sessionTokenScopes: [.monitor, .directoryRead, .pttRequest],
        channelState: .online
    )
    _ = lab.directoryStore.setTransmitDestination("site_27175.main", now: lab.now())
    lab.hub.setChannelState("site_27175.main", .stale)
    try await lab.coordinator.requestPTT(
        channelID: "site_27175.main",
        idempotencyKey: "stale-deny",
        wireNonce: "nonce-stale"
    )
    try await LabSignalingTestPump.step(hub: lab.hub, coordinator: lab.coordinator, now: lab.now())
    if case .denied = lab.store.snapshot.ptt {
        // ok
    } else {
        Issue.record("expected deny on stale destination")
    }
}

// MARK: - Lab helpers

private struct ConnectedLab {
    let hub: MockArcCommandHub
    let coordinator: ArcSessionCoordinator
    let store: ArcSessionStateStore
    let directoryStore: ArcDirectoryStore
    let now: () -> Date
}

@MainActor
private func connectedLab(
    sessionTokenScopes: Set<LeaseScope>,
    channelState: ChannelState = .online,
    now: @escaping @Sendable () -> Date = { ArcCommandDates.parse("2026-12-14T20:01:00Z")! },
    automaticTransmitRenewals: Bool = false,
    scheduleDelay: @escaping @Sendable (TimeInterval) async -> Void = { _ in },
    deferTransmitLeaseExpiryToManualEvaluation: Bool = true
) async throws -> ConnectedLab {
    let welcomeData = try loadPTTFixture("arc_command_hub_welcome.json")
    guard case .hubWelcome(let template) = try ArcCommandMessageCodec.parse(data: welcomeData) else {
        throw NSError(domain: "PTT", code: 1)
    }
    let hub = MockArcCommandHub(
        welcomeTemplate: template,
        initialChannelStates: ["site_27175.main": channelState],
        sessionGrantScopes: sessionTokenScopes
    )
    let coord = makeCoordinator(
        hub: hub,
        template: template,
        boot: "bootptt0000000000000000000001",
        now: now,
        automaticTransmitRenewals: automaticTransmitRenewals,
        scheduleDelay: scheduleDelay,
        deferTransmitLeaseExpiryToManualEvaluation: deferTransmitLeaseExpiryToManualEvaluation
    )
    hub.labLeaseRenewalConfirming = coord.coordinator
    try await LabSignalingTestPump.connectSession(
        hub: hub,
        coordinator: coord.coordinator,
        store: coord.store,
        directoryStore: coord.directoryStore,
        now: now()
    )
    return ConnectedLab(
        hub: hub,
        coordinator: coord.coordinator,
        store: coord.store,
        directoryStore: coord.directoryStore,
        now: now
    )
}

private struct CoordBundle {
    let coordinator: ArcSessionCoordinator
    let store: ArcSessionStateStore
    let directoryStore: ArcDirectoryStore
}

@MainActor
private func makeCoordinator(
    hub: MockArcCommandHub,
    template: HubWelcome,
    boot: String,
    now: @escaping @Sendable () -> Date = { ArcCommandDates.parse("2026-12-14T20:01:00Z")! },
    automaticTransmitRenewals: Bool = false,
    scheduleDelay: @escaping @Sendable (TimeInterval) async -> Void = { _ in },
    deferTransmitLeaseExpiryToManualEvaluation: Bool = true
) -> CoordBundle {
    let clientTransport = InMemorySignalingTransport(link: hub.link, role: .client)
    let discovery = StaticDiscoveryClient(
        document: HubDiscoveryDocument(
            hubID: template.hubID,
            signalingURL: URL(string: "wss://hub.example-club/signaling")!,
            oidcIssuer: URL(string: "https://auth.example-club/realms/mor")!
        )
    )
    let store = ArcSessionStateStore()
    let directoryStore = ArcDirectoryStore()
    let config = ArcSessionConfiguration(
        hubBaseURL: URL(string: "https://hub.example-club")!,
        selectedHubID: template.hubID,
        clientInstallID: "d4e5f60718293a4b5c6d7e8f901234ab",
        sessionBootID: boot,
        oidc: OIDCConfiguration(
            issuer: URL(string: "https://auth.example-club/realms/mor")!,
            clientID: "arc-command-ios",
            redirectURI: URL(string: "com.mor.arccommand:/oauth")!
        )
    )
    let coordinator = ArcSessionCoordinator(
        configuration: config,
        store: store,
        directoryStore: directoryStore,
        discovery: discovery,
        signaling: clientTransport,
        now: now,
        scheduleDelay: scheduleDelay,
        automaticTransmitRenewals: automaticTransmitRenewals,
        deferTransmitLeaseExpiryToManualEvaluation: deferTransmitLeaseExpiryToManualEvaluation
    )
    hub.labLeaseRenewalConfirming = coordinator
    return CoordBundle(coordinator: coordinator, store: store, directoryStore: directoryStore)
}

private func loadPTTFixture(_ name: String) throws -> Data {
    let base = name.replacingOccurrences(of: ".json", with: "")
    guard let url = Bundle.module.url(forResource: base, withExtension: "json", subdirectory: "Fixtures") else {
        throw NSError(domain: "PTTArbitrationTests", code: 1)
    }
    return try Data(contentsOf: url)
}

@MainActor
private func pumpUntilGranted(_ lab: ConnectedLab) async throws {
    try await LabSignalingTestPump.pumpUntil(hub: lab.hub, coordinator: lab.coordinator, now: lab.now()) {
        if case .granted = lab.store.snapshot.ptt { return true }
        return false
    }
}

@MainActor
private func pumpUntilReleased(_ lab: ConnectedLab) async throws {
    try await LabSignalingTestPump.pumpUntil(hub: lab.hub, coordinator: lab.coordinator, now: lab.now()) {
        lab.store.snapshot.ptt == .idle
    }
    try await LabSignalingTestPump.pumpUntil(hub: lab.hub, coordinator: lab.coordinator, now: lab.now()) {
        lab.hub.coreArbiterActiveGrantID(now: lab.now()) == nil
    }
}

private final class ManualTestClock: @unchecked Sendable {
    private let lock = NSLock()
    private var instant: Date

    init(start: Date) {
        instant = start
    }

    func advance(_ seconds: TimeInterval) {
        lock.lock()
        instant = instant.addingTimeInterval(seconds)
        lock.unlock()
    }

    func nowFn() -> @Sendable () -> Date {
        { [self] in
            self.lock.lock()
            defer { self.lock.unlock() }
            return self.instant
        }
    }
}

private actor SuspendedFeedbackGate: ArcPTTPermitFeedback {
    private var suspended: CheckedContinuation<Void, Never>?
    private var readyWaiters: [CheckedContinuation<Void, Never>] = []
    private var isSuspended = false
    private var releasedBeforeAwait = false

    func waitUntilSuspended() async {
        if isSuspended { return }
        await withCheckedContinuation { readyWaiters.append($0) }
    }

    func resume() {
        releasedBeforeAwait = true
        let cont = suspended
        suspended = nil
        isSuspended = false
        cont?.resume()
    }

    func permitRequesting() async {
        if releasedBeforeAwait {
            releasedBeforeAwait = false
            return
        }
        isSuspended = true
        let waiters = readyWaiters
        readyWaiters.removeAll()
        for waiter in waiters {
            waiter.resume()
        }
        if releasedBeforeAwait {
            releasedBeforeAwait = false
            isSuspended = false
            return
        }
        await withCheckedContinuation { (inner: CheckedContinuation<Void, Never>) in
            suspended = inner
        }
        isSuspended = false
    }

    func permitGranted() async {}
    func permitDenied(code: String) async {}
    func permitBusy() async {}
    func permitReleased() async {}
    func permitLeaseExpired() async {}
}