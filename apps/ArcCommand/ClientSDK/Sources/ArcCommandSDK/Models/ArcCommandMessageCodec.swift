import Foundation

public enum ArcCommandCodecError: Error, Equatable, Sendable {
    case unsupportedKind(String)
    case unsupportedSchemaVersion(Int)
    case kindMismatch(expected: String, actual: String)
}

public enum ArcCommandMessageCodec {
    public static let jsonDecoder: JSONDecoder = {
        let d = JSONDecoder()
        d.dateDecodingStrategy = .custom(ArcCommandDates.decode)
        return d
    }()

    public static let jsonEncoder: JSONEncoder = {
        let e = JSONEncoder()
        e.dateEncodingStrategy = .custom(ArcCommandDates.encode)
        e.outputFormatting = [.sortedKeys]
        return e
    }()

    public static func parse(data: Data) throws -> ArcCommandMessage {
        try parse(jsonObject: JSONSerialization.jsonObject(with: data))
    }

    public static func parse(jsonObject: Any) throws -> ArcCommandMessage {
        guard let dict = jsonObject as? [String: Any],
              let kind = dict["kind"] as? String
        else {
            throw ArcCommandCodecError.unsupportedKind("<missing>")
        }
        guard let header = dict["header"] as? [String: Any],
              let schema = header["schema_version"] as? Int
        else {
            throw ArcCommandCodecError.unsupportedSchemaVersion(-1)
        }
        guard schema == ArcCommandConstants.schemaVersion else {
            throw ArcCommandCodecError.unsupportedSchemaVersion(schema)
        }
        let data = try JSONSerialization.data(withJSONObject: dict)
        switch kind {
        case ClientHello.kind:
            return .clientHello(try jsonDecoder.decode(ClientHello.self, from: data))
        case HubWelcome.kind:
            return .hubWelcome(try jsonDecoder.decode(HubWelcome.self, from: data))
        case DirectorySubscribe.kind:
            return .directorySubscribe(try jsonDecoder.decode(DirectorySubscribe.self, from: data))
        case DirectorySnapshot.kind:
            return .directorySnapshot(try jsonDecoder.decode(DirectorySnapshot.self, from: data))
        case ClientPresence.kind:
            return .clientPresence(try jsonDecoder.decode(ClientPresence.self, from: data))
        case SitePresenceBatch.kind:
            return .sitePresenceBatch(try jsonDecoder.decode(SitePresenceBatch.self, from: data))
        case SessionLeaseGrant.kind:
            return .sessionLeaseGrant(try jsonDecoder.decode(SessionLeaseGrant.self, from: data))
        case SessionLeaseDenied.kind:
            return .sessionLeaseDenied(try jsonDecoder.decode(SessionLeaseDenied.self, from: data))
        case SessionHeartbeat.kind:
            return .sessionHeartbeat(try jsonDecoder.decode(SessionHeartbeat.self, from: data))
        case MediaNegotiate.kind:
            return .mediaNegotiate(try jsonDecoder.decode(MediaNegotiate.self, from: data))
        case MediaNegotiateAnswer.kind:
            return .mediaNegotiateAnswer(try jsonDecoder.decode(MediaNegotiateAnswer.self, from: data))
        case TxRequest.kind:
            return .txRequest(try jsonDecoder.decode(TxRequest.self, from: data))
        case TxDecision.kind:
            return .txDecision(try jsonDecoder.decode(TxDecision.self, from: data))
        case TxLeaseRenew.kind:
            return .txLeaseRenew(try jsonDecoder.decode(TxLeaseRenew.self, from: data))
        case TxRelease.kind:
            return .txRelease(try jsonDecoder.decode(TxRelease.self, from: data))
        default:
            throw ArcCommandCodecError.unsupportedKind(kind)
        }
    }

    public static func encode(_ message: ArcCommandMessage) throws -> Data {
        switch message {
        case .clientHello(let m):
            return try jsonEncoder.encode(m)
        case .hubWelcome(let m):
            return try jsonEncoder.encode(m)
        case .directorySubscribe(let m):
            return try jsonEncoder.encode(m)
        case .directorySnapshot(let m):
            return try jsonEncoder.encode(m)
        case .clientPresence(let m):
            return try jsonEncoder.encode(m)
        case .sitePresenceBatch(let m):
            return try jsonEncoder.encode(m)
        case .sessionLeaseGrant(let m):
            return try jsonEncoder.encode(m)
        case .sessionLeaseDenied(let m):
            return try jsonEncoder.encode(m)
        case .sessionHeartbeat(let m):
            return try jsonEncoder.encode(m)
        case .mediaNegotiate(let m):
            return try jsonEncoder.encode(m)
        case .mediaNegotiateAnswer(let m):
            return try jsonEncoder.encode(m)
        case .txRequest(let m):
            return try jsonEncoder.encode(m)
        case .txDecision(let m):
            return try jsonEncoder.encode(m)
        case .txLeaseRenew(let m):
            return try jsonEncoder.encode(m)
        case .txRelease(let m):
            return try jsonEncoder.encode(m)
        }
    }
}

enum ArcCommandDates {
    static func decode(_ decoder: Decoder) throws -> Date {
        let container = try decoder.singleValueContainer()
        let raw = try container.decode(String.self)
        if let d = parse(raw) {
            return d
        }
        throw DecodingError.dataCorruptedError(in: container, debugDescription: "Invalid ISO-8601 date: \(raw)")
    }

    static func encode(_ date: Date, encoder: Encoder) throws {
        var container = encoder.singleValueContainer()
        try container.encode(format(date))
    }

    static func parse(_ raw: String) -> Date? {
        let fractional = ISO8601DateFormatter()
        fractional.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        if let d = fractional.date(from: raw) { return d }
        let plain = ISO8601DateFormatter()
        plain.formatOptions = [.withInternetDateTime]
        return plain.date(from: raw)
    }

    static func format(_ date: Date) -> String {
        let fractional = ISO8601DateFormatter()
        fractional.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return fractional.string(from: date)
    }
}