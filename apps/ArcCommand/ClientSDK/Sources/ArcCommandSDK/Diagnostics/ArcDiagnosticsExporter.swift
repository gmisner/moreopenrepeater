import Foundation

public struct ArcDiagnosticsExportDocument: Codable, Sendable, Equatable {
    public static let exportVersion = 1

    public var exportVersion: Int
    public var exportedAt: Date
    public var hubID: String?
    public var sessionBootID: String?
    public var sessionLeaseToken: String?
    public var bearerAuthorization: String?
    public var snapshot: ArcDiagnosticsSnapshot
    public var droppedByCapacity: Int
    public var events: [ArcDiagnosticsEvent]
    public var topologySummary: ArcTopologyDiagnosticsSummary?

    public init(
        exportVersion: Int = ArcDiagnosticsExportDocument.exportVersion,
        exportedAt: Date,
        hubID: String?,
        sessionBootID: String?,
        sessionLeaseToken: String?,
        bearerAuthorization: String?,
        snapshot: ArcDiagnosticsExportDocumentSnapshot,
        droppedByCapacity: Int,
        events: [ArcDiagnosticsEvent],
        topologySummary: ArcTopologyDiagnosticsSummary? = nil
    ) {
        self.exportVersion = exportVersion
        self.exportedAt = exportedAt
        self.hubID = hubID
        self.sessionBootID = sessionBootID
        self.sessionLeaseToken = sessionLeaseToken
        self.bearerAuthorization = bearerAuthorization
        self.snapshot = snapshot.snapshot
        self.droppedByCapacity = droppedByCapacity
        self.events = events
        self.topologySummary = topologySummary
    }
}

public struct ArcDiagnosticsExportDocumentSnapshot: Sendable {
    public var snapshot: ArcDiagnosticsSnapshot

    public init(snapshot: ArcDiagnosticsSnapshot) {
        self.snapshot = snapshot
    }
}

extension ArcConnectionPhase: Codable {
    private enum CodingKeys: String, CodingKey {
        case tag, clientMajor, clientMinor, hubMajor, hubMinor, code, message
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        let tag = try container.decode(String.self, forKey: .tag)
        switch tag {
        case "disconnected": self = .disconnected
        case "discovering": self = .discovering
        case "authenticating": self = .authenticating
        case "connectingSignaling": self = .connectingSignaling
        case "awaitingWelcome": self = .awaitingWelcome
        case "active": self = .active
        case "unsupportedProtocol":
            let client = ProtocolVersion(
                major: try container.decode(Int.self, forKey: .clientMajor),
                minor: try container.decode(Int.self, forKey: .clientMinor)
            )
            let hub = ProtocolVersion(
                major: try container.decode(Int.self, forKey: .hubMajor),
                minor: try container.decode(Int.self, forKey: .hubMinor)
            )
            self = .unsupportedProtocol(client: client, hub: hub)
        case "failed":
            self = .failed(
                code: try container.decode(String.self, forKey: .code),
                message: try container.decode(String.self, forKey: .message)
            )
        default:
            self = .disconnected
        }
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        switch self {
        case .disconnected:
            try container.encode("disconnected", forKey: .tag)
        case .discovering:
            try container.encode("discovering", forKey: .tag)
        case .authenticating:
            try container.encode("authenticating", forKey: .tag)
        case .connectingSignaling:
            try container.encode("connectingSignaling", forKey: .tag)
        case .awaitingWelcome:
            try container.encode("awaitingWelcome", forKey: .tag)
        case .active:
            try container.encode("active", forKey: .tag)
        case .unsupportedProtocol(let client, let hub):
            try container.encode("unsupportedProtocol", forKey: .tag)
            try container.encode(client.major, forKey: .clientMajor)
            try container.encode(client.minor, forKey: .clientMinor)
            try container.encode(hub.major, forKey: .hubMajor)
            try container.encode(hub.minor, forKey: .hubMinor)
        case .failed(let code, let message):
            try container.encode("failed", forKey: .tag)
            try container.encode(code, forKey: .code)
            try container.encode(message, forKey: .message)
        }
    }
}

public enum ArcDiagnosticsExporter {
    @MainActor
    public static func makeDocument(
        collector: ArcDiagnosticsCollector,
        sessionSnapshot: ArcSessionSnapshot,
        sessionBootID: String?,
        bearerAuthorization: String?,
        topologyController: ArcTopologyController? = nil,
        now: Date
    ) -> ArcDiagnosticsExportDocument {
        let topologySummary = topologyController.map {
            ArcTopologyPolicy.diagnosticsSummary(from: $0.snapshot)
        }
        let raw = ArcDiagnosticsExportDocument(
            exportedAt: now,
            hubID: sessionSnapshot.selectedHubID,
            sessionBootID: sessionBootID,
            sessionLeaseToken: sessionSnapshot.sessionLeaseToken,
            bearerAuthorization: bearerAuthorization,
            snapshot: ArcDiagnosticsExportDocumentSnapshot(snapshot: collector.snapshot),
            droppedByCapacity: collector.droppedByCapacity,
            events: collector.events,
            topologySummary: topologySummary
        )
        return ArcDiagnosticsRedaction.redactExportRoot(raw)
    }

    public static func encodeJSON(_ document: ArcDiagnosticsExportDocument) throws -> Data {
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .iso8601
        encoder.outputFormatting = [.sortedKeys]
        return try encoder.encode(document)
    }
}