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

    public init(unavailable: ()) {
        availability = .unavailable
        value = nil
    }

    public init(measured value: Double) {
        availability = .measured
        self.value = value
    }

    public var roundedMilliseconds: Int? {
        guard availability == .measured, let value else { return nil }
        return Int(value.rounded())
    }
}

public struct ArcMeasuredRatio: Equatable, Sendable, Codable {
    public var availability: ArcMetricAvailability
    /// Fraction in \[0, 1\] when measured (e.g. packet loss).
    public var value: Double?

    public init(unavailable: ()) {
        availability = .unavailable
        value = nil
    }

    public init(measured value: Double) {
        availability = .measured
        self.value = min(1, max(0, value))
    }

    public var percentLabel: String? {
        guard availability == .measured, let value else { return nil }
        return String(format: "%.1f%%", value * 100)
    }
}