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