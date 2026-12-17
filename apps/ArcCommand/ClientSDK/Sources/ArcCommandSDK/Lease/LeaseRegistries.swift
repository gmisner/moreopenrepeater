import Foundation

struct LeaseRecord {
    let token: String
    var expiresAt: Date
    let scopes: Set<LeaseScope>
    var lastHeartbeatAt: Date

    func isExpired(at now: Date) -> Bool {
        now >= expiresAt
    }

    func missedHeartbeats(at now: Date, intervalSeconds: TimeInterval, missLimit: Int) -> Bool {
        let age = now.timeIntervalSince(lastHeartbeatAt)
        return age > intervalSeconds * Double(missLimit)
    }
}

/// Session operator lease registry (hub ↔ client simulation).
public final class LeaseRegistry: @unchecked Sendable {
    private let lock = NSLock()
    public let heartbeatIntervalSeconds: TimeInterval
    public let missLimit: Int
    private var leases: [String: LeaseRecord] = [:]

    public init(
        heartbeatIntervalSeconds: TimeInterval = ArcCommandConstants.heartbeatIntervalSeconds,
        missLimit: Int = ArcCommandConstants.heartbeatMissLimit
    ) {
        self.heartbeatIntervalSeconds = heartbeatIntervalSeconds
        self.missLimit = missLimit
    }

    public func grant(token: String, expiresAt: Date, scopes: Set<LeaseScope>, now: Date) {
        lock.lock()
        defer { lock.unlock() }
        leases[token] = LeaseRecord(
            token: token,
            expiresAt: expiresAt,
            scopes: scopes,
            lastHeartbeatAt: now
        )
    }

    public func revokeAll() {
        lock.lock()
        defer { lock.unlock() }
        leases.removeAll()
    }

    public func revoke(token: String) {
        lock.lock()
        defer { lock.unlock() }
        leases.removeValue(forKey: token)
    }

    public func heartbeat(token: String, now: Date) -> Bool {
        lock.lock()
        defer { lock.unlock() }
        guard var rec = leases[token] else { return false }
        if rec.isExpired(at: now) || rec.missedHeartbeats(at: now, intervalSeconds: heartbeatIntervalSeconds, missLimit: missLimit) {
            leases.removeValue(forKey: token)
            return false
        }
        rec.lastHeartbeatAt = now
        leases[token] = rec
        return true
    }

    public func validate(token: String, scope: LeaseScope, now: Date) -> Bool {
        lock.lock()
        defer { lock.unlock() }
        guard let rec = leases[token] else { return false }
        if rec.isExpired(at: now) || rec.missedHeartbeats(at: now, intervalSeconds: heartbeatIntervalSeconds, missLimit: missLimit) {
            leases.removeValue(forKey: token)
            return false
        }
        return rec.scopes.contains(scope)
    }
}

struct ActiveTxLeaseRecord {
    let grantID: String
    var expiresAt: Date
}

/// Core-enforced short TX lease + renewal simulation.
public final class ActiveTxLeaseRegistry: @unchecked Sendable {
    private let lock = NSLock()
    public let ttlSeconds: TimeInterval
    public let renewalCadenceSeconds: TimeInterval
    private var grants: [String: ActiveTxLeaseRecord] = [:]

    public init(
        ttlSeconds: TimeInterval = ArcCommandConstants.activeTxLeaseTTLSeconds,
        renewalCadenceSeconds: TimeInterval = ArcCommandConstants.activeTxLeaseRenewalCadenceSeconds
    ) {
        self.ttlSeconds = ttlSeconds
        self.renewalCadenceSeconds = renewalCadenceSeconds
    }

    @discardableResult
    public func issue(grantID: String, now: Date) -> Date {
        let expires = now.addingTimeInterval(ttlSeconds)
        return adopt(grantID: grantID, expiresAt: expires)
    }

    @discardableResult
    public func adopt(grantID: String, expiresAt: Date) -> Date {
        lock.lock()
        defer { lock.unlock() }
        grants[grantID] = ActiveTxLeaseRecord(grantID: grantID, expiresAt: expiresAt)
        return expiresAt
    }

    public func renew(grantID: String, now: Date) -> Bool {
        lock.lock()
        defer { lock.unlock() }
        guard let rec = grants[grantID], now < rec.expiresAt else {
            return false
        }
        grants[grantID] = ActiveTxLeaseRecord(grantID: grantID, expiresAt: now.addingTimeInterval(ttlSeconds))
        return true
    }

    public func release(grantID: String) {
        lock.lock()
        defer { lock.unlock() }
        grants.removeValue(forKey: grantID)
    }

    public func isValid(grantID: String, now: Date) -> Bool {
        lock.lock()
        defer { lock.unlock() }
        guard let rec = grants[grantID] else { return false }
        return now < rec.expiresAt
    }
}