import Foundation

/// Versioned, nonsensitive workspace payload per network profile (#534 / ADR 0019).
public enum ArcWorkspaceSchema {
    public static let current = 2
    public static let minReadable = 1
}

public enum ArcWorkspaceDropReason: String, Codable, Sendable, Equatable {
    case channelRemoved = "workspace.channel_removed"
    case channelUnknown = "workspace.channel_unknown"
    case channelUnauthorized = "workspace.channel_unauthorized"
    case transmitNeverRestored = "workspace.transmit_never_restored"
    case boundsExceeded = "workspace.bounds_exceeded"
}

public struct ArcWorkspaceChannelDrop: Sendable, Equatable {
    public var channelID: String
    public var reason: ArcWorkspaceDropReason

    public init(channelID: String, reason: ArcWorkspaceDropReason) {
        self.channelID = channelID
        self.reason = reason
    }
}

/// Dashboard layout shared by operator + dispatch shells (no TX fields).
public struct ArcWorkspaceDashboardLayout: Sendable, Codable, Equatable {
    public var listenVolume: Double?
    public var sidebarWidth: Double?
    public var channelColumnMinimumWidth: Double?
    public var showsActivityTimeline: Bool?
    public var txPanelPinned: Bool?
    public var scanPresentation: String?

    public init(
        listenVolume: Double? = nil,
        sidebarWidth: Double? = nil,
        channelColumnMinimumWidth: Double? = nil,
        showsActivityTimeline: Bool? = nil,
        txPanelPinned: Bool? = nil,
        scanPresentation: String? = nil
    ) {
        self.listenVolume = listenVolume
        self.sidebarWidth = sidebarWidth
        self.channelColumnMinimumWidth = channelColumnMinimumWidth
        self.showsActivityTimeline = showsActivityTimeline
        self.txPanelPinned = txPanelPinned
        self.scanPresentation = scanPresentation
    }
}

public enum ArcWorkspaceMonitorModePayload: Codable, Sendable, Equatable {
    case idle
    case singleChannel(String)
    case traditionalScan(channelOrder: [String], dwellSeconds: Double, hangSeconds: Double)
    case priorityScan(
        channelOrder: [String],
        dwellSeconds: Double,
        hangSeconds: Double,
        priorityChannelIDs: [String]
    )
    case visualOnly([String])

    enum CodingKeys: String, CodingKey {
        case kind
        case channelID = "channel_id"
        case channelOrder = "channel_order"
        case dwellSeconds = "dwell_seconds"
        case hangSeconds = "hang_seconds"
        case priorityChannelIDs = "priority_channel_ids"
        case channelIDs = "channel_ids"
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        let kind = try container.decode(String.self, forKey: .kind)
        switch kind {
        case "idle":
            self = .idle
        case "single":
            self = .singleChannel(try container.decode(String.self, forKey: .channelID))
        case "traditional_scan":
            self = .traditionalScan(
                channelOrder: try container.decode([String].self, forKey: .channelOrder),
                dwellSeconds: try container.decode(Double.self, forKey: .dwellSeconds),
                hangSeconds: try container.decode(Double.self, forKey: .hangSeconds)
            )
        case "priority_scan":
            self = .priorityScan(
                channelOrder: try container.decode([String].self, forKey: .channelOrder),
                dwellSeconds: try container.decode(Double.self, forKey: .dwellSeconds),
                hangSeconds: try container.decode(Double.self, forKey: .hangSeconds),
                priorityChannelIDs: try container.decode([String].self, forKey: .priorityChannelIDs)
            )
        case "visual_only":
            self = .visualOnly(try container.decode([String].self, forKey: .channelIDs))
        default:
            self = .idle
        }
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        switch self {
        case .idle:
            try container.encode("idle", forKey: .kind)
        case .singleChannel(let id):
            try container.encode("single", forKey: .kind)
            try container.encode(id, forKey: .channelID)
        case .traditionalScan(let order, let dwell, let hang):
            try container.encode("traditional_scan", forKey: .kind)
            try container.encode(order, forKey: .channelOrder)
            try container.encode(dwell, forKey: .dwellSeconds)
            try container.encode(hang, forKey: .hangSeconds)
        case .priorityScan(let order, let dwell, let hang, let priorities):
            try container.encode("priority_scan", forKey: .kind)
            try container.encode(order, forKey: .channelOrder)
            try container.encode(dwell, forKey: .dwellSeconds)
            try container.encode(hang, forKey: .hangSeconds)
            try container.encode(priorities, forKey: .priorityChannelIDs)
        case .visualOnly(let ids):
            try container.encode("visual_only", forKey: .kind)
            try container.encode(ids, forKey: .channelIDs)
        }
    }
}

public struct ArcWorkspaceChannelGainPayload: Codable, Sendable, Equatable {
    public var channelID: String
    public var volume: Float
    public var isMuted: Bool

    enum CodingKeys: String, CodingKey {
        case channelID = "channel_id"
        case volume
        case isMuted = "is_muted"
    }

    public init(channelID: String, volume: Float, isMuted: Bool) {
        self.channelID = channelID
        self.volume = volume
        self.isMuted = isMuted
    }
}

/// Persisted snapshot. **Never** stores credentials; stored TX ids are hints only.
public struct ArcWorkspaceSnapshot: Sendable, Codable, Equatable {
    public var schemaVersion: Int
    public var networkProfileID: String
    public var favoriteChannelIDs: [String]
    public var manualMonitorChannelIDs: [String]
    public var monitorMode: ArcWorkspaceMonitorModePayload
    public var scanPaused: Bool
    public var channelGains: [ArcWorkspaceChannelGainPayload]
    public var layout: ArcWorkspaceDashboardLayout
    /// Lab/UI hint only — restore must never apply as active TX.
    public var rememberedTransmitChannelID: String?

    enum CodingKeys: String, CodingKey {
        case schemaVersion = "schema_version"
        case networkProfileID = "network_profile_id"
        case favoriteChannelIDs = "favorite_channel_ids"
        case manualMonitorChannelIDs = "manual_monitor_channel_ids"
        case monitorMode = "monitor_mode"
        case scanPaused = "scan_paused"
        case channelGains = "channel_gains"
        case layout
        case rememberedTransmitChannelID = "remembered_transmit_channel_id"
    }

    public init(
        networkProfileID: String,
        favoriteChannelIDs: [String],
        manualMonitorChannelIDs: [String],
        monitorMode: ArcWorkspaceMonitorModePayload,
        scanPaused: Bool,
        channelGains: [ArcWorkspaceChannelGainPayload],
        layout: ArcWorkspaceDashboardLayout,
        rememberedTransmitChannelID: String? = nil
    ) {
        self.schemaVersion = ArcWorkspaceSchema.current
        self.networkProfileID = networkProfileID
        self.favoriteChannelIDs = favoriteChannelIDs
        self.manualMonitorChannelIDs = manualMonitorChannelIDs
        self.monitorMode = monitorMode
        self.scanPaused = scanPaused
        self.channelGains = channelGains
        self.layout = layout
        self.rememberedTransmitChannelID = rememberedTransmitChannelID
    }
}

public struct ArcNamedWorkspace: Sendable, Codable, Equatable, Identifiable {
    public var id: String
    public var name: String
    public var updatedAt: Date
    public var snapshot: ArcWorkspaceSnapshot

    public init(id: String, name: String, updatedAt: Date, snapshot: ArcWorkspaceSnapshot) {
        self.id = id
        self.name = name
        self.updatedAt = updatedAt
        self.snapshot = snapshot
    }
}

/// On-disk catalog for one network profile (isolated from other profiles).
public struct ArcWorkspaceProfileCatalog: Sendable, Codable, Equatable {
    public var schemaVersion: Int
    public var networkProfileID: String
    public var favoriteChannelIDs: [String]
    public var namedWorkspaces: [ArcNamedWorkspace]

    enum CodingKeys: String, CodingKey {
        case schemaVersion = "schema_version"
        case networkProfileID = "network_profile_id"
        case favoriteChannelIDs = "favorite_channel_ids"
        case namedWorkspaces = "named_workspaces"
    }

    public init(networkProfileID: String, favoriteChannelIDs: [String], namedWorkspaces: [ArcNamedWorkspace]) {
        self.schemaVersion = ArcWorkspaceSchema.current
        self.networkProfileID = networkProfileID
        self.favoriteChannelIDs = favoriteChannelIDs
        self.namedWorkspaces = namedWorkspaces
    }
}

public struct ArcWorkspaceRestoreResult: Sendable, Equatable {
    public var appliedSnapshot: ArcWorkspaceSnapshot
    public var droppedChannels: [ArcWorkspaceChannelDrop]
    public var transmitHintChannelID: String?
    public var transmitWasStripped: Bool

    public init(
        appliedSnapshot: ArcWorkspaceSnapshot,
        droppedChannels: [ArcWorkspaceChannelDrop],
        transmitHintChannelID: String?,
        transmitWasStripped: Bool
    ) {
        self.appliedSnapshot = appliedSnapshot
        self.droppedChannels = droppedChannels
        self.transmitHintChannelID = transmitHintChannelID
        self.transmitWasStripped = transmitWasStripped
    }
}

/// Channel visibility for restore validation (directory + optional JWT channel allow-list).
public struct ArcWorkspaceChannelContext: Sendable, Equatable {
    public var knownChannelIDs: Set<String>
    public var transmitAuthorizedChannelIDs: Set<String>?

    public init(knownChannelIDs: Set<String>, transmitAuthorizedChannelIDs: Set<String>? = nil) {
        self.knownChannelIDs = knownChannelIDs
        self.transmitAuthorizedChannelIDs = transmitAuthorizedChannelIDs
    }

    public func isAuthorizedForWorkspace(_ channelID: String) -> Bool {
        guard knownChannelIDs.contains(channelID) else { return false }
        guard let allow = transmitAuthorizedChannelIDs else { return true }
        return allow.contains(channelID)
    }
}