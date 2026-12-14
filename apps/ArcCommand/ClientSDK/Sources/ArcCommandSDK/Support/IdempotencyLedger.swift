import Foundation

public final class IdempotencyLedger: @unchecked Sendable {
    private let lock = NSLock()
    private let maxEntries: Int
    private var deadlines: [String: Date] = [:]

    public init(maxEntries: Int = 1024) {
        self.maxEntries = maxEntries
    }

    public var count: Int {
        lock.lock()
        defer { lock.unlock() }
        return deadlines.count
    }

    /// Returns `false` when the key is already remembered (duplicate).
    public func record(key: String, deadline: Date, now: Date) -> Bool {
        lock.lock()
        defer { lock.unlock() }
        prune(now: now)
        if deadlines[key] != nil {
            return false
        }
        if deadlines.count >= maxEntries,
           let evict = deadlines.min(by: { $0.value < $1.value })?.key
        {
            deadlines.removeValue(forKey: evict)
        }
        deadlines[key] = deadline
        return true
    }

    public func forget(key: String) {
        lock.lock()
        defer { lock.unlock() }
        deadlines.removeValue(forKey: key)
    }

    private func prune(now: Date) {
        deadlines = deadlines.filter { $0.value > now }
    }
}