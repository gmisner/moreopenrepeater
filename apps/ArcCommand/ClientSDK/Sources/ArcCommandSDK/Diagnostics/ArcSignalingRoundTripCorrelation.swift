import Foundation

/// Monotonic time sample for correlated signaling RTT (WSS ping/pong uses this later).
public struct ArcMonotonicInstant: Sendable, Equatable {
    public var nanosecondsSinceBoot: UInt64

    public init(nanosecondsSinceBoot: UInt64) {
        self.nanosecondsSinceBoot = nanosecondsSinceBoot
    }
}

/// Injectable clock; never substitute wall-clock `Date` for RTT deltas.
public protocol ArcDiagnosticsMonotonicClock: Sendable {
    func now() -> ArcMonotonicInstant
}

/// Matched ping/pong pair with RTT derived on a monotonic clock.
public struct ArcMatchedSignalingRoundTripSample: Sendable, Equatable {
    public var correlationID: String
    public var rttNanoseconds: UInt64
    public var pongReceivedAt: Date

    public init(correlationID: String, rttNanoseconds: UInt64, pongReceivedAt: Date) {
        self.correlationID = correlationID
        self.rttNanoseconds = rttNanoseconds
        self.pongReceivedAt = pongReceivedAt
    }

    public var rttMilliseconds: Double {
        Double(rttNanoseconds) / 1_000_000.0
    }
}