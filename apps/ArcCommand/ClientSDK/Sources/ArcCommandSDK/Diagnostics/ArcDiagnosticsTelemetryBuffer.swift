import Foundation

/// Bounded in-memory ring of diagnostic events with explicit drop counting (#537).
@MainActor
public struct ArcDiagnosticsTelemetryBuffer {
    public private(set) var events: [ArcDiagnosticsEvent] = []
    public private(set) var droppedByCapacity: Int = 0
    public let capacity: Int

    public init(capacity: Int) {
        precondition(capacity > 0)
        self.capacity = capacity
    }

    public mutating func append(_ event: ArcDiagnosticsEvent) {
        if events.count >= capacity {
            events.removeFirst()
            droppedByCapacity += 1
        }
        events.append(event)
    }

    public mutating func removeAll() {
        events.removeAll()
    }

    public func orderedNewestFirst() -> [ArcDiagnosticsEvent] {
        events.reversed()
    }
}