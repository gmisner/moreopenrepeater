import Foundation

/// FIFO queue with a hard capacity; oldest entries drop on overflow.
public struct BoundedQueue<Element: Sendable>: Sendable {
    public private(set) var droppedCount: Int = 0
    private var storage: [Element] = []
    public let capacity: Int

    public init(capacity: Int) {
        precondition(capacity > 0)
        self.capacity = capacity
    }

    public var count: Int { storage.count }

    public mutating func enqueue(_ element: Element) {
        if storage.count >= capacity {
            storage.removeFirst()
            droppedCount += 1
        }
        storage.append(element)
    }

    public mutating func dequeue() -> Element? {
        guard !storage.isEmpty else { return nil }
        return storage.removeFirst()
    }

    public mutating func removeAll() {
        storage.removeAll()
    }
}