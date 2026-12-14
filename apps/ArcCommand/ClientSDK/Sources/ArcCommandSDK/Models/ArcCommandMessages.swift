import Foundation

public struct ClientHello: Codable, Hashable, Sendable {
    public static let kind = "client.hello"

    public var kind: String
    public var header: MessageHeader
    public var clientInstallID: String
    public var deviceModel: String
    public var protocolVersion: ProtocolVersion
    public var selectedHubID: String
    public var signalingTransport: SignalingTransport
    public var mediaTransport: MediaTransport
    public var authMethod: ClientAuthMethod
    public var mediaOffer: MediaOffer
    public var operatorRef: String?
    public var sessionBootID: String
    public var sessionAffinityHint: String?

    enum CodingKeys: String, CodingKey {
        case kind, header
        case protocolVersion = "protocol"
        case clientInstallID = "client_install_id"
        case deviceModel = "device_model"
        case selectedHubID = "selected_hub_id"
        case signalingTransport = "signaling_transport"
        case mediaTransport = "media_transport"
        case authMethod = "auth_method"
        case mediaOffer = "media_offer"
        case operatorRef = "operator_ref"
        case sessionBootID = "session_boot_id"
        case sessionAffinityHint = "session_affinity_hint"
    }
}

public struct HubWelcome: Codable, Hashable, Sendable {
    public static let kind = "hub.welcome"

    public var kind: String
    public var header: MessageHeader
    public var hubID: String
    public var protocolVersion: ProtocolVersion
    public var signalingTransport: SignalingTransport
    public var mediaTransport: MediaTransport
    public var mediaProfile: MediaProfile
    public var authPolicy: HubAuthPolicy
    public var freshnessPolicy: ChannelFreshnessPolicy
    public var sessionLeaseWallSeconds: Double
    public var heartbeatIntervalSeconds: Double
    public var txLeaseInitialSeconds: Double
    public var txLeaseRenewalSeconds: Double
    public var sessionAffinityID: String
    public var sites: [String]
    public var capabilities: [String]

    enum CodingKeys: String, CodingKey {
        case kind, header
        case protocolVersion = "protocol", sites, capabilities
        case hubID = "hub_id"
        case signalingTransport = "signaling_transport"
        case mediaTransport = "media_transport"
        case mediaProfile = "media_profile"
        case authPolicy = "auth_policy"
        case freshnessPolicy = "freshness_policy"
        case sessionLeaseWallSeconds = "session_lease_wall_s"
        case heartbeatIntervalSeconds = "heartbeat_interval_s"
        case txLeaseInitialSeconds = "tx_lease_initial_s"
        case txLeaseRenewalSeconds = "tx_lease_renewal_s"
        case sessionAffinityID = "session_affinity_id"
    }
}

public struct DirectorySubscribe: Codable, Hashable, Sendable {
    public static let kind = "directory.subscribe"
    public var kind: String
    public var header: MessageHeader
    public var channelIDs: [String]
    public var includeOffline: Bool

    enum CodingKeys: String, CodingKey {
        case kind, header
        case channelIDs = "channel_ids"
        case includeOffline = "include_offline"
    }
}

public struct DirectorySnapshot: Codable, Hashable, Sendable {
    public static let kind = "directory.snapshot"
    public var kind: String
    public var header: MessageHeader
    public var channels: [ChannelRef]
    public var generatedAt: Date
    public var freshnessPolicy: ChannelFreshnessPolicy

    enum CodingKeys: String, CodingKey {
        case kind, header, channels
        case generatedAt = "generated_at"
        case freshnessPolicy = "freshness_policy"
    }
}

public struct ClientPresence: Codable, Hashable, Sendable {
    public static let kind = "presence.client"
    public var kind: String
    public var header: MessageHeader
    public var foreground: Bool
    public var monitoringChannelIDs: [String]

    enum CodingKeys: String, CodingKey {
        case kind, header, foreground
        case monitoringChannelIDs = "monitoring_channel_ids"
    }
}

public struct SitePresenceBatch: Codable, Hashable, Sendable {
    public static let kind = "presence.sites"
    public var kind: String
    public var header: MessageHeader
    public var rows: [SitePresenceRow]
}

public struct SessionLeaseGrant: Codable, Hashable, Sendable {
    public static let kind = "lease.granted"
    public var kind: String
    public var header: MessageHeader
    public var leaseToken: String
    public var expiresAt: Date
    public var scopes: [LeaseScope]
    public var renewable: Bool
    public var heartbeatIntervalSeconds: Double
    public var sessionLeaseWallSeconds: Double

    enum CodingKeys: String, CodingKey {
        case kind, header, scopes, renewable
        case leaseToken = "lease_token"
        case expiresAt = "expires_at"
        case heartbeatIntervalSeconds = "heartbeat_interval_s"
        case sessionLeaseWallSeconds = "session_lease_wall_s"
    }
}

public struct SessionLeaseDenied: Codable, Hashable, Sendable {
    public static let kind = "lease.denied"
    public var kind: String
    public var header: MessageHeader
    public var error: StructuredError
}

public struct SessionHeartbeat: Codable, Hashable, Sendable {
    public static let kind = "session.heartbeat"
    public var kind: String
    public var header: MessageHeader
    public var leaseToken: String

    enum CodingKeys: String, CodingKey {
        case kind, header
        case leaseToken = "lease_token"
    }
}

public struct MediaNegotiate: Codable, Hashable, Sendable {
    public static let kind = "media.negotiate"
    public var kind: String
    public var header: MessageHeader
    public var leaseToken: String
    public var offer: MediaOffer

    enum CodingKeys: String, CodingKey {
        case kind, header, offer
        case leaseToken = "lease_token"
    }
}

public struct MediaNegotiateAnswer: Codable, Hashable, Sendable {
    public static let kind = "media.negotiate.answer"
    public var kind: String
    public var header: MessageHeader
    public var profile: MediaProfile
}

public struct TxRequest: Codable, Hashable, Sendable {
    public static let kind = "tx.request"
    public var kind: String
    public var header: MessageHeader
    public var leaseToken: String
    public var channelID: String
    public var idempotencyKey: String
    public var deadline: Date
    public var wireNonce: String

    enum CodingKeys: String, CodingKey {
        case kind, header, deadline
        case leaseToken = "lease_token"
        case channelID = "channel_id"
        case idempotencyKey = "idempotency_key"
        case wireNonce = "wire_nonce"
    }

    public func isExpired(at now: Date) -> Bool {
        now >= deadline
    }
}

public struct TxDecision: Codable, Hashable, Sendable {
    public static let kind = "tx.decision"
    public var kind: String
    public var header: MessageHeader
    public var status: TxStatus
    public var grantID: String?
    public var txLeaseExpiresAt: Date?
    public var txLeaseRenewalSeconds: Double?
    public var error: StructuredError?

    enum CodingKeys: String, CodingKey {
        case kind, header, status, error
        case grantID = "grant_id"
        case txLeaseExpiresAt = "tx_lease_expires_at"
        case txLeaseRenewalSeconds = "tx_lease_renewal_s"
    }
}

public struct TxLeaseRenew: Codable, Hashable, Sendable {
    public static let kind = "tx.lease.renew"
    public var kind: String
    public var header: MessageHeader
    public var leaseToken: String
    public var grantID: String
    public var wireNonce: String

    enum CodingKeys: String, CodingKey {
        case kind, header
        case leaseToken = "lease_token"
        case grantID = "grant_id"
        case wireNonce = "wire_nonce"
    }
}

public struct TxRelease: Codable, Hashable, Sendable {
    public static let kind = "tx.release"
    public var kind: String
    public var header: MessageHeader
    public var leaseToken: String
    public var grantID: String
    public var wireNonce: String

    enum CodingKeys: String, CodingKey {
        case kind, header
        case leaseToken = "lease_token"
        case grantID = "grant_id"
        case wireNonce = "wire_nonce"
    }
}

public enum ArcCommandMessage: Sendable {
    case clientHello(ClientHello)
    case hubWelcome(HubWelcome)
    case directorySubscribe(DirectorySubscribe)
    case directorySnapshot(DirectorySnapshot)
    case clientPresence(ClientPresence)
    case sitePresenceBatch(SitePresenceBatch)
    case sessionLeaseGrant(SessionLeaseGrant)
    case sessionLeaseDenied(SessionLeaseDenied)
    case sessionHeartbeat(SessionHeartbeat)
    case mediaNegotiate(MediaNegotiate)
    case mediaNegotiateAnswer(MediaNegotiateAnswer)
    case txRequest(TxRequest)
    case txDecision(TxDecision)
    case txLeaseRenew(TxLeaseRenew)
    case txRelease(TxRelease)

    public var kind: String {
        switch self {
        case .clientHello: ClientHello.kind
        case .hubWelcome: HubWelcome.kind
        case .directorySubscribe: DirectorySubscribe.kind
        case .directorySnapshot: DirectorySnapshot.kind
        case .clientPresence: ClientPresence.kind
        case .sitePresenceBatch: SitePresenceBatch.kind
        case .sessionLeaseGrant: SessionLeaseGrant.kind
        case .sessionLeaseDenied: SessionLeaseDenied.kind
        case .sessionHeartbeat: SessionHeartbeat.kind
        case .mediaNegotiate: MediaNegotiate.kind
        case .mediaNegotiateAnswer: MediaNegotiateAnswer.kind
        case .txRequest: TxRequest.kind
        case .txDecision: TxDecision.kind
        case .txLeaseRenew: TxLeaseRenew.kind
        case .txRelease: TxRelease.kind
        }
    }
}