import Foundation

public struct MessageSource: Codable, Hashable, Sendable {
    public var module: String
    public var version: String

    public init(module: String, version: String) {
        self.module = module
        self.version = version
    }
}

public struct MessageHeader: Codable, Hashable, Sendable {
    public var schemaVersion: Int
    public var messageID: String
    public var emittedAt: Date
    public var bootID: String
    public var seq: Int
    public var source: MessageSource
    public var correlationID: String?
    public var requestID: String?

    enum CodingKeys: String, CodingKey {
        case schemaVersion = "schema_version"
        case messageID = "message_id"
        case emittedAt = "emitted_at"
        case bootID = "boot_id"
        case seq
        case source
        case correlationID = "correlation_id"
        case requestID = "request_id"
    }
}

public struct StructuredError: Codable, Hashable, Sendable {
    public var code: String
    public var message: String
    public var retryable: Bool
    public var retryAfterSeconds: Double?
    public var details: [String: JSONValue]

    enum CodingKeys: String, CodingKey {
        case code, message, retryable, details
        case retryAfterSeconds = "retry_after_s"
    }

    public init(
        code: String,
        message: String,
        retryable: Bool = false,
        retryAfterSeconds: Double? = nil,
        details: [String: JSONValue] = [:]
    ) {
        self.code = code
        self.message = message
        self.retryable = retryable
        self.retryAfterSeconds = retryAfterSeconds
        self.details = details
    }
}

/// Lightweight JSON object bag for error details (redaction happens upstream in Python).
public enum JSONValue: Codable, Hashable, Sendable {
    case string(String)
    case number(Double)
    case bool(Bool)
    case object([String: JSONValue])
    case array([JSONValue])
    case null

    public init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        if container.decodeNil() {
            self = .null
        } else if let v = try? container.decode(Bool.self) {
            self = .bool(v)
        } else if let v = try? container.decode(Double.self) {
            self = .number(v)
        } else if let v = try? container.decode(String.self) {
            self = .string(v)
        } else if let v = try? container.decode([String: JSONValue].self) {
            self = .object(v)
        } else if let v = try? container.decode([JSONValue].self) {
            self = .array(v)
        } else {
            throw DecodingError.dataCorruptedError(in: container, debugDescription: "Unsupported JSON value")
        }
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.singleValueContainer()
        switch self {
        case .string(let s): try container.encode(s)
        case .number(let n): try container.encode(n)
        case .bool(let b): try container.encode(b)
        case .object(let o): try container.encode(o)
        case .array(let a): try container.encode(a)
        case .null: try container.encodeNil()
        }
    }
}

public struct Freshness: Codable, Hashable, Sendable {
    public var observedAt: Date
    public var maxAgeSeconds: Double

    enum CodingKeys: String, CodingKey {
        case observedAt = "observed_at"
        case maxAgeSeconds = "max_age_s"
    }

    public func age(at now: Date) -> TimeInterval {
        now.timeIntervalSince(observedAt)
    }

    public func isStale(at now: Date) -> Bool {
        age(at: now) > maxAgeSeconds
    }
}