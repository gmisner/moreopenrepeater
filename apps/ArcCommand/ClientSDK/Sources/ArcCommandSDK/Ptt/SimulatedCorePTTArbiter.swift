import Foundation

/// In-process **fake core** PTT arbiter for single-site lab/simulation only (#530).
public final class SimulatedCorePTTArbiter: @unchecked Sendable {
    public struct Grant: Equatable, Sendable {
        public var grantID: String
        public var hubGrantSessionKey: String
        public var channelID: String
        public var siteID: String
        public var issuedAt: Date
        public var expiresAt: Date
    }

    public enum RequestOutcome: Equatable, Sendable {
        case granted(Grant)
        case denied(code: String, message: String, retryable: Bool)
        case duplicate
        case expired
    }

    public enum ReleaseOutcome: Equatable, Sendable {
        case released
        case notActive
        case grantMismatch
        case sessionMismatch
    }

    private let lock = NSLock()
    private let ttlSeconds: TimeInterval
    private var activeGrant: Grant?
    private var idempotency: IdempotencyLedger
    private var replay: ReplayGuard
    private var lastSeqBySession: [String: Int] = [:]
    private var grantCounter = 0

    public init(
        ttlSeconds: TimeInterval = ArcCommandConstants.activeTxLeaseTTLSeconds,
        idempotency: IdempotencyLedger = IdempotencyLedger(),
        replay: ReplayGuard = ReplayGuard()
    ) {
        self.ttlSeconds = ttlSeconds
        self.idempotency = idempotency
        self.replay = replay
    }

    public func activeGrantSnapshot(now: Date) -> Grant? {
        lock.lock()
        defer { lock.unlock() }
        sweepExpired(now: now)
        return activeGrant
    }

    public func submitRequest(
        hubGrantSessionKey: String,
        channelID: String,
        idempotencyKey: String,
        wireNonce: String,
        deadline: Date,
        seq: Int,
        now: Date
    ) -> RequestOutcome {
        lock.lock()
        defer { lock.unlock() }
        sweepExpired(now: now)

        if let last = lastSeqBySession[hubGrantSessionKey], seq <= last {
            return .denied(
                code: "tx.sequence_stale",
                message: "header.seq must increase monotonically within the Hub session epoch.",
                retryable: false
            )
        }
        lastSeqBySession[hubGrantSessionKey] = seq

        if !replay.checkAndRecord(key: "\(hubGrantSessionKey):\(wireNonce)", now: now) {
            return .denied(
                code: "tx.replay_rejected",
                message: "wire_nonce was already used.",
                retryable: false
            )
        }
        if now >= deadline {
            return .expired
        }

        let scopedIdem = "\(hubGrantSessionKey):\(idempotencyKey)"
        if !idempotency.record(key: scopedIdem, deadline: deadline, now: now) {
            return .duplicate
        }

        if activeGrant != nil {
            return .denied(
                code: "tx.busy",
                message: "An active transmit grant already exists for this site.",
                retryable: true
            )
        }

        grantCounter += 1
        let grantID = "core-grant-\(grantCounter)"
        let expires = now.addingTimeInterval(ttlSeconds)
        let site = Self.siteID(from: channelID)
        let grant = Grant(
            grantID: grantID,
            hubGrantSessionKey: hubGrantSessionKey,
            channelID: channelID,
            siteID: site,
            issuedAt: now,
            expiresAt: expires
        )
        activeGrant = grant
        return .granted(grant)
    }

    /// TTL resets to **acceptedAt + ttl** (not additive on prior expiry).
    public func renew(
        grantID: String,
        hubGrantSessionKey: String,
        acceptedAt: Date
    ) -> Date? {
        lock.lock()
        defer { lock.unlock() }
        guard var grant = activeGrant,
              grant.grantID == grantID,
              grant.hubGrantSessionKey == hubGrantSessionKey,
              acceptedAt >= grant.issuedAt
        else {
            return nil
        }
        guard acceptedAt < grant.expiresAt else { return nil }
        let prior = grant.expiresAt
        let next = acceptedAt.addingTimeInterval(ttlSeconds)
        guard next > prior else { return nil }
        grant.expiresAt = next
        activeGrant = grant
        return grant.expiresAt
    }

    public func release(grantID: String, hubGrantSessionKey: String) -> ReleaseOutcome {
        lock.lock()
        defer { lock.unlock() }
        guard let grant = activeGrant else { return .notActive }
        guard grant.grantID == grantID else { return .grantMismatch }
        guard grant.hubGrantSessionKey == hubGrantSessionKey else { return .sessionMismatch }
        activeGrant = nil
        return .released
    }

    @discardableResult
    public func revokeGrant(grantID: String, now: Date) -> Grant? {
        lock.lock()
        defer { lock.unlock() }
        guard let grant = activeGrant, grant.grantID == grantID else { return nil }
        activeGrant = nil
        _ = now
        return grant
    }

    public func expireGrants(now: Date) {
        lock.lock()
        defer { lock.unlock() }
        sweepExpired(now: now)
    }

    private func sweepExpired(now: Date) {
        if let grant = activeGrant, now >= grant.expiresAt {
            activeGrant = nil
        }
    }

    private static func siteID(from channelID: String) -> String {
        if let dot = channelID.firstIndex(of: ".") {
            return String(channelID[..<dot])
        }
        return channelID
    }
}