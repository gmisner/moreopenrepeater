import Foundation
import Testing
@testable import ArcCommandSDK

private let historyNow = ArcCommandDates.parse("2026-12-14T20:05:00Z")!

@Test @MainActor func transmissionHistoryOrdering() {
    let store = ArcTransmissionHistoryStore(policy: ArcTransmissionHistoryPolicy(maxRecordCount: 32, maxAgeSeconds: 3600))
    let base = historyNow
    store.ingestLabActivity(channelID: "ch.a", channelLabel: "A", activity: .receiving, now: base)
    store.ingestLabActivity(channelID: "ch.b", channelLabel: "B", activity: .receiving, now: base.addingTimeInterval(2))
    let ordered = store.orderedRecords()
    #expect(ordered.count >= 2)
    #expect(ordered[0].channelID == "ch.b")
    #expect(ordered[1].channelID == "ch.a")
}

@Test @MainActor func transmissionHistoryReconnectDeduplicates() {
    let store = ArcTransmissionHistoryStore()
    let header = MessageHeader(
        schemaVersion: 1,
        messageID: "evt00000000000000000000000001",
        emittedAt: historyNow,
        bootID: "boot1",
        seq: 10,
        source: MessageSource(module: "test", version: "0"),
        correlationID: nil,
        requestID: nil
    )
    let speaker = SpeakerIdentity(
        speakerRef: "speaker:site:rx:abc",
        callsign: "K7TEST",
        displayName: nil,
        sourceSiteID: "site_27175",
        sourceType: .localRF,
        verification: SpeakerVerification(level: .unverified, verifiedAt: nil)
    )
    let batch = SitePresenceBatch(
        kind: SitePresenceBatch.kind,
        header: header,
        rows: [
            SitePresenceRow(
                siteID: "site_27175",
                state: .online,
                lastSeenAt: historyNow,
                freshness: Freshness(observedAt: historyNow, maxAgeSeconds: 5),
                activeSpeaker: speaker
            ),
        ]
    )
    store.ingestSitePresence(batch, channelResolver: { _ in "site_27175.main" }, channelLabel: { _ in "Main" }, now: historyNow)
    let countAfterFirst = store.records.count
    store.ingestSitePresence(batch, channelResolver: { _ in "site_27175.main" }, channelLabel: { _ in "Main" }, now: historyNow)
    #expect(store.records.count == countAfterFirst)
    #expect(store.deduplicatedEvents == 1)
}

@Test @MainActor func transmissionHistoryRetentionBounds() {
    let store = ArcTransmissionHistoryStore(policy: ArcTransmissionHistoryPolicy(maxRecordCount: 3, maxAgeSeconds: 60))
    for index in 0..<6 {
        store.ingestLabActivity(
            channelID: "ch.\(index)",
            channelLabel: "L\(index)",
            activity: .receiving,
            now: historyNow.addingTimeInterval(Double(index))
        )
    }
    #expect(store.records.count <= 3)
    #expect(store.droppedByRetention >= 3)
}

@Test @MainActor func transmissionHistoryMissingGrantFieldsDoNotConfirm() {
    let store = ArcTransmissionHistoryStore()
    var decision = TxDecision(
        kind: TxDecision.kind,
        header: MessageHeader(
            schemaVersion: 1,
            messageID: "txdec-missing-grant",
            emittedAt: historyNow,
            bootID: "boot",
            seq: 1,
            source: MessageSource(module: "hub", version: "0"),
            correlationID: nil,
            requestID: nil
        ),
        status: .granted,
        grantID: nil,
        txLeaseExpiresAt: nil,
        txLeaseRenewalSeconds: nil,
        error: nil
    )
    store.ingestTxDecision(decision, channelLabel: { _ in "TX" }, now: historyNow)
    let row = store.records.first
    #expect(row?.txState == .denied)
    #expect(!ArcTransmissionHistoryPresentation.confirmedTransmitChrome(for: row!))

    decision.grantID = "grant0123456789abcdef0123456789ab"
    decision.txLeaseExpiresAt = historyNow.addingTimeInterval(1)
    decision.header.messageID = "txdec-granted"
    store.ingestTxDecision(decision, channelLabel: { _ in "TX" }, now: historyNow)
    let confirmed = store.records.first { $0.txState == .confirmed }
    #expect(confirmed != nil)
    #expect(ArcTransmissionHistoryPresentation.confirmedTransmitChrome(for: confirmed!))
}

@Test @MainActor func txRequestNeverRendersAsConfirmedTransmit() {
    let store = ArcTransmissionHistoryStore()
    let request = TxRequest(
        kind: TxRequest.kind,
        header: MessageHeader(
            schemaVersion: 1,
            messageID: "txreq001",
            emittedAt: historyNow,
            bootID: "boot",
            seq: 2,
            source: MessageSource(module: "client", version: "0"),
            correlationID: nil,
            requestID: nil
        ),
        leaseToken: "redacted-in-wire",
        channelID: "ch.tx",
        idempotencyKey: "idem-1",
        deadline: historyNow.addingTimeInterval(30),
        wireNonce: "nonce"
    )
    store.ingestTxRequest(request, channelLabel: "TX", now: historyNow)
    let row = store.records.first!
    #expect(row.txState == .requested)
    #expect(!ArcTransmissionHistoryPresentation.confirmedTransmitChrome(for: row))
}

@Test @MainActor func txDecisionUsesRequestChannelNotCurrentDestination() {
    let store = ArcTransmissionHistoryStore()
    let requestHeader = MessageHeader(
        schemaVersion: 1,
        messageID: "txreq-channel-a",
        emittedAt: historyNow,
        bootID: "boot",
        seq: 1,
        source: MessageSource(module: "client", version: "0"),
        correlationID: nil,
        requestID: nil
    )
    let request = TxRequest(
        kind: TxRequest.kind,
        header: requestHeader,
        leaseToken: "lease",
        channelID: "ch.a",
        idempotencyKey: "idem-a",
        deadline: historyNow.addingTimeInterval(30),
        wireNonce: "nonce"
    )
    store.ingestTxRequest(request, channelLabel: "Alpha", now: historyNow)

    let decision = TxDecision(
        kind: TxDecision.kind,
        header: MessageHeader(
            schemaVersion: 1,
            messageID: "txdec-grant-a",
            emittedAt: historyNow.addingTimeInterval(0.5),
            bootID: "hub",
            seq: 2,
            source: MessageSource(module: "hub", version: "0"),
            correlationID: nil,
            requestID: requestHeader.messageID
        ),
        status: .granted,
        grantID: "grant-aaaa1111bbbb2222cccc3333dddd4444",
        txLeaseExpiresAt: historyNow.addingTimeInterval(1),
        txLeaseRenewalSeconds: 0.25,
        error: nil
    )
    store.ingestTxDecision(
        decision,
        channelLabel: { id in
            switch id {
            case "ch.a": "Alpha"
            case "ch.b": "Bravo"
            default: nil
            }
        },
        now: historyNow
    )

    let confirmed = store.records.first { $0.txState == .confirmed }
    #expect(confirmed?.channelID == "ch.a")
    #expect(confirmed?.channelLabel == "Alpha")
    #expect(store.records.contains { $0.channelID == "ch.b" && $0.txState == .confirmed } == false)
}

private func labTxRequest(messageID: String, channelID: String, emittedAt: Date, seq: Int) -> TxRequest {
    TxRequest(
        kind: TxRequest.kind,
        header: MessageHeader(
            schemaVersion: 1,
            messageID: messageID,
            emittedAt: emittedAt,
            bootID: "boot",
            seq: seq,
            source: MessageSource(module: "client", version: "0"),
            correlationID: nil,
            requestID: nil
        ),
        leaseToken: "redacted",
        channelID: channelID,
        idempotencyKey: "idem-\(messageID)",
        deadline: emittedAt.addingTimeInterval(30),
        wireNonce: "nonce"
    )
}

private func labTxDecision(
    messageID: String,
    requestID: String,
    emittedAt: Date,
    seq: Int,
    status: TxStatus = .denied
) -> TxDecision {
    TxDecision(
        kind: TxDecision.kind,
        header: MessageHeader(
            schemaVersion: 1,
            messageID: messageID,
            emittedAt: emittedAt,
            bootID: "hub",
            seq: seq,
            source: MessageSource(module: "hub", version: "0"),
            correlationID: nil,
            requestID: requestID
        ),
        status: status,
        grantID: nil,
        txLeaseExpiresAt: nil,
        txLeaseRenewalSeconds: nil,
        error: nil
    )
}

@Test @MainActor func pendingTxRequestEvictedByCapacity() {
    let policy = ArcTransmissionHistoryPolicy(
        maxRecordCount: 64,
        maxAgeSeconds: 3600,
        maxPendingTxRequestCount: 2,
        maxPendingTxRequestAgeSeconds: 3600
    )
    let store = ArcTransmissionHistoryStore(policy: policy)
    for index in 0..<3 {
        let req = labTxRequest(
            messageID: "txreq-pending-\(index)",
            channelID: "ch.\(index)",
            emittedAt: historyNow.addingTimeInterval(Double(index)),
            seq: index + 1
        )
        store.ingestTxRequest(req, channelLabel: "L\(index)", now: historyNow.addingTimeInterval(Double(index)))
    }
    #expect(store.pendingTxRequestCount == 2)
    #expect(store.evictedPendingTxRequests == 1)

    store.ingestTxDecision(
        labTxDecision(
            messageID: "txdec-evicted-0",
            requestID: "txreq-pending-0",
            emittedAt: historyNow.addingTimeInterval(10),
            seq: 10
        ),
        channelLabel: { _ in "Wrong" },
        now: historyNow.addingTimeInterval(10)
    )
    let evictedRow = store.records.first { $0.eventMessageID == "txdec-evicted-0" }
    #expect(evictedRow?.channelID == "unknown")
}

@Test @MainActor func pendingTxRequestEvictedByAge() {
    let policy = ArcTransmissionHistoryPolicy(
        maxRecordCount: 64,
        maxAgeSeconds: 86_400,
        maxPendingTxRequestCount: 64,
        maxPendingTxRequestAgeSeconds: 60
    )
    let store = ArcTransmissionHistoryStore(policy: policy)
    let request = labTxRequest(
        messageID: "txreq-stale",
        channelID: "ch.stale",
        emittedAt: historyNow.addingTimeInterval(-120),
        seq: 1
    )
    store.ingestTxRequest(request, channelLabel: "Stale", now: historyNow)
    #expect(store.pendingTxRequestCount == 0)
    #expect(store.evictedPendingTxRequests == 1)
}

@Test @MainActor func lateTxDecisionAfterPendingEvictionUsesUnknownChannel() {
    let policy = ArcTransmissionHistoryPolicy(
        maxRecordCount: 64,
        maxAgeSeconds: 3600,
        maxPendingTxRequestCount: 1,
        maxPendingTxRequestAgeSeconds: 3600
    )
    let store = ArcTransmissionHistoryStore(policy: policy)
    store.ingestTxRequest(
        labTxRequest(messageID: "txreq-old", channelID: "ch.old", emittedAt: historyNow, seq: 1),
        channelLabel: "Old",
        now: historyNow
    )
    store.ingestTxRequest(
        labTxRequest(messageID: "txreq-new", channelID: "ch.new", emittedAt: historyNow.addingTimeInterval(1), seq: 2),
        channelLabel: "New",
        now: historyNow.addingTimeInterval(1)
    )
    #expect(store.evictedPendingTxRequests == 1)

    let decision = labTxDecision(
        messageID: "txdec-late",
        requestID: "txreq-old",
        emittedAt: historyNow.addingTimeInterval(2),
        seq: 3
    )
    store.ingestTxDecision(decision, channelLabel: { _ in "ShouldNotUse" }, now: historyNow.addingTimeInterval(2))
    let denied = store.records.first { $0.eventMessageID == "txdec-late" }
    #expect(denied?.channelID == "unknown")
    #expect(denied?.channelLabel == nil)
}

@Test @MainActor func replayedAndNeverAnsweredTxRequestsStayBounded() {
    let policy = ArcTransmissionHistoryPolicy(
        maxRecordCount: 8,
        maxAgeSeconds: 3600,
        maxPendingTxRequestCount: 4,
        maxPendingTxRequestAgeSeconds: 3600
    )
    let store = ArcTransmissionHistoryStore(policy: policy)
    let request = labTxRequest(messageID: "txreq-replay", channelID: "ch.replay", emittedAt: historyNow, seq: 1)

    for _ in 0..<20 {
        store.ingestTxRequest(request, channelLabel: "Replay", now: historyNow)
    }
    #expect(store.deduplicatedEvents == 19)
    #expect(store.pendingTxRequestCount == 1)
    #expect(store.evictedPendingTxRequests == 0)

    for index in 0..<20 {
        let req = labTxRequest(
            messageID: "txreq-open-\(index)",
            channelID: "ch.open.\(index)",
            emittedAt: historyNow.addingTimeInterval(Double(index)),
            seq: index + 2
        )
        store.ingestTxRequest(req, channelLabel: "Open\(index)", now: historyNow.addingTimeInterval(Double(index)))
    }
    #expect(store.pendingTxRequestCount == 4)
    #expect(store.evictedPendingTxRequests == 17)
}

@Test func transmissionHistoryPrivacySurface() {
    let mirror = Mirror(reflecting: ArcTransmissionHistoryRecord(
        id: "1",
        eventMessageID: "m1",
        sequence: 1,
        bootID: "b",
        direction: .rx,
        channelID: "ch",
        startedAt: historyNow
    ))
    let labels = Set(mirror.children.compactMap(\.label))
    for forbidden in ArcTransmissionHistoryPrivacy.forbiddenMetadataKeys {
        #expect(!labels.contains(forbidden))
    }
}