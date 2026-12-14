import Foundation
import Testing
@testable import ArcCommandSDK

private let contractNow = ArcCommandDates.parse("2026-12-14T20:01:00Z")!

@Test func sessionLeaseHeartbeatMisses() {
    let leases = LeaseRegistry(heartbeatIntervalSeconds: 2, missLimit: 2)
    let token = "lease_token_abc123def456ghi789"
    leases.grant(
        token: token,
        expiresAt: contractNow.addingTimeInterval(300),
        scopes: [.pttRequest],
        now: contractNow
    )
    #expect(leases.validate(token: token, scope: .pttRequest, now: contractNow))
    let stale = contractNow.addingTimeInterval(5)
    #expect(!leases.validate(token: token, scope: .pttRequest, now: stale))
}

@Test func lateHeartbeatDoesNotReviveSession() {
    let leases = LeaseRegistry(heartbeatIntervalSeconds: 2, missLimit: 2)
    let token = "lease_token_abc123def456ghi789"
    leases.grant(
        token: token,
        expiresAt: contractNow.addingTimeInterval(300),
        scopes: [.pttRequest],
        now: contractNow
    )
    let missed = contractNow.addingTimeInterval(5)
    #expect(!leases.validate(token: token, scope: .pttRequest, now: missed))
    #expect(!leases.heartbeat(token: token, now: missed))
}

@Test func activeTxLeaseRenewalTTL() {
    let reg = ActiveTxLeaseRegistry(ttlSeconds: ArcCommandConstants.activeTxLeaseTTLSeconds)
    let grantID = "grant00112233445566778899aabbccdd"
    let expires = reg.issue(grantID: grantID, now: contractNow)
    #expect(reg.isValid(grantID: grantID, now: contractNow))
    #expect(expires == contractNow.addingTimeInterval(1.0))
    let boundary = contractNow.addingTimeInterval(1.0)
    #expect(!reg.isValid(grantID: grantID, now: boundary))
    let renewAt = contractNow.addingTimeInterval(0.8)
    #expect(reg.renew(grantID: grantID, now: renewAt))
    #expect(reg.isValid(grantID: grantID, now: renewAt.addingTimeInterval(0.99)))
    #expect(!reg.isValid(grantID: grantID, now: renewAt.addingTimeInterval(1.0)))
}

@Test func channelFreshnessThresholds() {
    let policy = ChannelFreshnessPolicy()
    let seen = contractNow.addingTimeInterval(-3)
    #expect(ArcCommandPolicy.channelStateFromLastSeen(lastSeenAt: seen, now: contractNow, policy: policy) == .online)
    #expect(ArcCommandPolicy.channelStateFromLastSeen(lastSeenAt: contractNow.addingTimeInterval(-6), now: contractNow, policy: policy) == .stale)
    #expect(ArcCommandPolicy.channelStateFromLastSeen(lastSeenAt: contractNow.addingTimeInterval(-16), now: contractNow, policy: policy) == .offline)
    #expect(ArcCommandPolicy.channelStateFromLastSeen(lastSeenAt: seen, now: contractNow, policy: policy, disconnected: true) == .offline)
}

@Test func txScreeningStaleAndOffline() throws {
    let leases = LeaseRegistry()
    leases.grant(
        token: "lease_token_abc123def456ghi789",
        expiresAt: contractNow.addingTimeInterval(300),
        scopes: [.pttRequest],
        now: contractNow
    )
    let req = try makeTxRequest(nonce: "nonce_stale_test_00", key: "ptt-stale-test-key-000001")
    let stale = TxScreening.screenTxRequest(req, now: contractNow, ledger: IdempotencyLedger(), replay: ReplayGuard(), leases: leases, channelState: .stale)
    #expect(stale.0 == .denied)
    #expect(stale.1?.code == "tx.destination_stale")
    let req2 = try makeTxRequest(nonce: "nonce_stale_test_01", key: "ptt-stale-test-key-010001")
    let offline = TxScreening.screenTxRequest(req2, now: contractNow, ledger: IdempotencyLedger(), replay: ReplayGuard(), leases: leases, channelState: .offline)
    #expect(offline.1?.code == "tx.destination_offline")
}

@Test func implicitUnknownChannelDeniesTx() throws {
    let leases = LeaseRegistry()
    leases.grant(
        token: "lease_token_abc123def456ghi789",
        expiresAt: contractNow.addingTimeInterval(300),
        scopes: [.pttRequest],
        now: contractNow
    )
    let req = try makeTxRequest(nonce: "nonce001122334455", key: "ptt-hold-2026-12-14T20:01:00Z-gearm")
    let result = TxScreening.screenTxRequest(req, now: contractNow, ledger: IdempotencyLedger(), replay: ReplayGuard(), leases: leases)
    #expect(result.0 == .denied)
    #expect(result.1?.code == "tx.destination_unknown")
}

private func makeTxRequest(nonce: String, key: String) throws -> TxRequest {
    let data = try loadTxFixture()
    var req = try ArcCommandMessageCodec.parse(data: data)
    guard case .txRequest(var tx) = req else {
        throw NSError(domain: "test", code: 1)
    }
    tx.wireNonce = nonce
    tx.idempotencyKey = key
    return tx
}

private func loadTxFixture() throws -> Data {
    guard let url = Bundle.module.url(forResource: "arc_command_tx_request", withExtension: "json", subdirectory: "Fixtures") else {
        throw NSError(domain: "ArcCommandSDKTests", code: 1)
    }
    return try Data(contentsOf: url)
}