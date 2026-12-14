import Foundation

/// Bounded nonce ledger for TX wire replay protection.
public final class ReplayGuard: @unchecked Sendable {
    private let lock = NSLock()
    private let maxEntries: Int
    private let ttlSeconds: TimeInterval
  private var seenAt: [String: Date] = [:]

    public init(maxEntries: Int = 4096, ttlSeconds: TimeInterval = 3600) {
        self.maxEntries = maxEntries
        self.ttlSeconds = ttlSeconds
    }

  public func checkAndRecord(key: String, now: Date) -> Bool {
        lock.lock()
        defer { lock.unlock() }
        prune(now: now)
        if seenAt[key] != nil {
            return false
        }
        if seenAt.count >= maxEntries, let oldest = seenAt.min(by: { $0.value < $1.value })?.key {
            seenAt.removeValue(forKey: oldest)
        }
        seenAt[key] = now
        return true
    }

    private func prune(now: Date) {
        let cutoff = now.addingTimeInterval(-ttlSeconds)
        seenAt = seenAt.filter { $0.value >= cutoff }
    }
}