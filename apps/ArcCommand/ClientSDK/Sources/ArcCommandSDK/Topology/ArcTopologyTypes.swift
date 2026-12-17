import Foundation

/// Hub-published fixed site coordinates (`SiteLocation` redacted for handset; never operator GPS).
public struct ArcPublishedSiteCoordinate: Codable, Hashable, Sendable {
    public var siteID: String
    public var latitude: Double
    public var longitude: Double
    public var displayLabel: String?

    enum CodingKeys: String, CodingKey {
        case siteID = "site_id"
        case latitude
        case longitude
        case displayLabel = "display_label"
    }

    public init(siteID: String, latitude: Double, longitude: Double, displayLabel: String? = nil) {
        self.siteID = siteID
        self.latitude = latitude
        self.longitude = longitude
        self.displayLabel = displayLabel
    }
}

/// Lab hub-aggregated topology slice (Arc peer rows + published coordinates). Not a draft v0.1 wire kind;
/// mock Hub telemetry only until Hub aggregation lands (#536 / ADR 0017).
public struct ArcHubTopologyTelemetry: Codable, Hashable, Sendable {
    public var peerLinks: [ArcTopologyPeerRow]
    public var publishedCoordinates: [ArcPublishedSiteCoordinate]
    public var generatedAt: Date

    enum CodingKeys: String, CodingKey {
        case peerLinks = "peer_links"
        case publishedCoordinates = "published_coordinates"
        case generatedAt = "generated_at"
    }

    public init(
        peerLinks: [ArcTopologyPeerRow] = [],
        publishedCoordinates: [ArcPublishedSiteCoordinate] = [],
        generatedAt: Date
    ) {
        self.peerLinks = peerLinks
        self.publishedCoordinates = publishedCoordinates
        self.generatedAt = generatedAt
    }
}

public struct ArcTopologyPeerRow: Codable, Hashable, Sendable, Identifiable {
    public var peerID: String
    public var localSiteID: String
    public var remoteSiteID: String
    public var remoteLabel: String
    public var bridge: Bool
    public var state: ChannelState
    public var lastSeenAt: Date?

    public var id: String { peerID }

    enum CodingKeys: String, CodingKey {
        case peerID = "peer_id"
        case localSiteID = "local_site_id"
        case remoteSiteID = "remote_site_id"
        case remoteLabel = "remote_label"
        case bridge
        case state
        case lastSeenAt = "last_seen_at"
    }

    public init(
        peerID: String,
        localSiteID: String,
        remoteSiteID: String,
        remoteLabel: String,
        bridge: Bool = false,
        state: ChannelState = .unknown,
        lastSeenAt: Date? = nil
    ) {
        self.peerID = peerID
        self.localSiteID = localSiteID
        self.remoteSiteID = remoteSiteID
        self.remoteLabel = remoteLabel
        self.bridge = bridge
        self.state = state
        self.lastSeenAt = lastSeenAt
    }
}

public enum ArcTopologyRowKind: String, Sendable, Equatable {
    case site
    case peer
    case bridge
}

public struct ArcTopologyListRow: Sendable, Equatable, Identifiable {
    public var id: String
    public var kind: ArcTopologyRowKind
    public var title: String
    public var subtitle: String?
    public var freshness: ArcTopologyFreshnessIndicator
    public var siteID: String?

    public init(
        id: String,
        kind: ArcTopologyRowKind,
        title: String,
        subtitle: String? = nil,
        freshness: ArcTopologyFreshnessIndicator,
        siteID: String? = nil
    ) {
        self.id = id
        self.kind = kind
        self.title = title
        self.subtitle = subtitle
        self.freshness = freshness
        self.siteID = siteID
    }
}

/// Text + symbol for status (not color-only).
public struct ArcTopologyFreshnessIndicator: Sendable, Equatable {
    public var state: ChannelState
    public var statusLabel: String
    public var systemImageName: String

    public init(state: ChannelState, statusLabel: String, systemImageName: String) {
        self.state = state
        self.statusLabel = statusLabel
        self.systemImageName = systemImageName
    }
}

public struct ArcTopologyMapAnnotation: Sendable, Equatable, Identifiable {
    public var id: String
    public var title: String
    public var latitude: Double
    public var longitude: Double
    public var freshness: ArcTopologyFreshnessIndicator
    public var accessibilityLabel: String

    public init(
        id: String,
        title: String,
        latitude: Double,
        longitude: Double,
        freshness: ArcTopologyFreshnessIndicator,
        accessibilityLabel: String
    ) {
        self.id = id
        self.title = title
        self.latitude = latitude
        self.longitude = longitude
        self.freshness = freshness
        self.accessibilityLabel = accessibilityLabel
    }
}

public struct ArcTopologyDiagnosticsSummary: Codable, Sendable, Equatable {
    public var siteRowCount: Int
    public var peerRowCount: Int
    public var bridgeRowCount: Int
    public var mapAnnotationCount: Int

    public init(
        siteRowCount: Int = 0,
        peerRowCount: Int = 0,
        bridgeRowCount: Int = 0,
        mapAnnotationCount: Int = 0
    ) {
        self.siteRowCount = siteRowCount
        self.peerRowCount = peerRowCount
        self.bridgeRowCount = bridgeRowCount
        self.mapAnnotationCount = mapAnnotationCount
    }
}

public struct ArcTopologySnapshot: Sendable, Equatable {
    public var rows: [ArcTopologyListRow]
    public var mapAnnotations: [ArcTopologyMapAnnotation]
    public var generatedAt: Date?

    public init(rows: [ArcTopologyListRow] = [], mapAnnotations: [ArcTopologyMapAnnotation] = [], generatedAt: Date? = nil) {
        self.rows = rows
        self.mapAnnotations = mapAnnotations
        self.generatedAt = generatedAt
    }
}