import Foundation

/// Whether a numeric diagnostic is explicitly missing vs measured (never fabricated).
public enum ArcMetricAvailability: String, Codable, Sendable, Equatable {
    case unavailable
    case measured
}

public struct ArcMeasuredMilliseconds: Equatable, Sendable, Codable {
    public var availability: ArcMetricAvailability
    /// Present only when `availability == .measured`.
    public var value: Double?
    /// Wall-clock freshness for the measurement; unset when unavailable.
    public var sampledAt: Date?

    public init(unavailable: ()) {
        availability = .unavailable
        value = nil
        sampledAt = nil
    }

    public init(measured value: Double, sampledAt: Date? = nil) {
        availability = .measured
        self.value = value
        self.sampledAt = sampledAt
    }

    public var roundedMilliseconds: Int? {
        guard availability == .measured, let value else { return nil }
        return Int(value.rounded())
    }
}

public struct ArcMeasuredRatio: Equatable, Sendable, Codable {
    public var availability: ArcMetricAvailability
    /// Fraction in \[0, 1\] when measured (e.g. local signaling send-queue drops).
    public var value: Double?
    public var sampledAt: Date?

    public init(unavailable: ()) {
        availability = .unavailable
        value = nil
        sampledAt = nil
    }

    public init(measured value: Double, sampledAt: Date? = nil) {
        availability = .measured
        self.value = min(1, max(0, value))
        self.sampledAt = sampledAt
    }

    public var percentLabel: String? {
        guard availability == .measured, let value else { return nil }
        return String(format: "%.1f%%", value * 100)
    }
}