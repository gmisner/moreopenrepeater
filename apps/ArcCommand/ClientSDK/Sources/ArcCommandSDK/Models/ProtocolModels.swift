import Foundation

public struct ProtocolVersion: Codable, Hashable, Sendable {
    public var major: Int
    public var minor: Int

    public init(major: Int, minor: Int) {
        self.major = major
        self.minor = minor
    }
}

public struct ChannelFreshnessPolicy: Codable, Hashable, Sendable {
    public var staleAfterSeconds: Double
    public var offlineAfterSeconds: Double

    enum CodingKeys: String, CodingKey {
        case staleAfterSeconds = "stale_after_s"
        case offlineAfterSeconds = "offline_after_s"
    }

    public init(
        staleAfterSeconds: Double = ArcCommandConstants.defaultStaleAfterSeconds,
        offlineAfterSeconds: Double = ArcCommandConstants.defaultOfflineAfterSeconds
    ) {
        self.staleAfterSeconds = staleAfterSeconds
        self.offlineAfterSeconds = offlineAfterSeconds
    }
}

public struct HubAuthPolicy: Codable, Hashable, Sendable {
    public var allowedMethods: [ClientAuthMethod]
    public var oidcIssuer: String?
    public var localAuthEnabled: Bool
    public var dashboardTokenPermitted: Bool

    enum CodingKeys: String, CodingKey {
        case allowedMethods = "allowed_methods"
        case oidcIssuer = "oidc_issuer"
        case localAuthEnabled = "local_auth_enabled"
        case dashboardTokenPermitted = "dashboard_token_permitted"
    }
}

public struct MediaProfile: Codable, Hashable, Sendable {
    public var codec: ClientCodec
    public var frameMs: Int
    public var sampleRateHz: Int
    public var mediaTransport: MediaTransport

    enum CodingKeys: String, CodingKey {
        case codec
        case frameMs = "frame_ms"
        case sampleRateHz = "sample_rate_hz"
        case mediaTransport = "media_transport"
    }
}

public struct MediaOffer: Codable, Hashable, Sendable {
    public var codecs: [ClientCodec]
    public var frameMs: Int
    public var mediaTransport: MediaTransport

    public init(codecs: [ClientCodec], frameMs: Int, mediaTransport: MediaTransport) {
        self.codecs = codecs
        self.frameMs = frameMs
        self.mediaTransport = mediaTransport
    }

    enum CodingKeys: String, CodingKey {
        case codecs
        case frameMs = "frame_ms"
        case mediaTransport = "media_transport"
    }
}

public struct SpeakerVerification: Codable, Hashable, Sendable {
    public var level: SpeakerVerificationLevel
    public var verifiedAt: Date?

    enum CodingKeys: String, CodingKey {
        case level
        case verifiedAt = "verified_at"
    }
}

public struct SpeakerIdentity: Codable, Hashable, Sendable {
    public var speakerRef: String
    public var callsign: String?
    public var displayName: String?
    public var sourceSiteID: String
    public var sourceType: SpeakerSourceType
    public var verification: SpeakerVerification

    enum CodingKeys: String, CodingKey {
        case speakerRef = "speaker_ref"
        case callsign
        case displayName = "display_name"
        case sourceSiteID = "source_site_id"
        case sourceType = "source_type"
        case verification
    }
}

public struct ChannelRef: Codable, Hashable, Sendable {
    public var channelID: String
    public var siteID: String
    public var label: String
    public var talkgroupID: UInt32
    public var serviceClass: ServiceClass
    public var pttAllowed: Bool
    public var state: ChannelState
    public var freshness: Freshness?
    public var lastSeenAt: Date?

    public init(
        channelID: String,
        siteID: String,
        label: String,
        talkgroupID: UInt32,
        serviceClass: ServiceClass,
        pttAllowed: Bool,
        state: ChannelState,
        freshness: Freshness? = nil,
        lastSeenAt: Date? = nil
    ) {
        self.channelID = channelID
        self.siteID = siteID
        self.label = label
        self.talkgroupID = talkgroupID
        self.serviceClass = serviceClass
        self.pttAllowed = pttAllowed
        self.state = state
        self.freshness = freshness
        self.lastSeenAt = lastSeenAt
    }

    enum CodingKeys: String, CodingKey {
        case channelID = "channel_id"
        case siteID = "site_id"
        case label
        case talkgroupID = "talkgroup_id"
        case serviceClass = "service_class"
        case pttAllowed = "ptt_allowed"
        case state
        case freshness
        case lastSeenAt = "last_seen_at"
    }
}

public struct SitePresenceRow: Codable, Hashable, Sendable {
    public var siteID: String
    public var state: ChannelState
    public var lastSeenAt: Date
    public var freshness: Freshness
    public var activeSpeaker: SpeakerIdentity?

    enum CodingKeys: String, CodingKey {
        case siteID = "site_id"
        case state
        case lastSeenAt = "last_seen_at"
        case freshness
        case activeSpeaker = "active_speaker"
    }
}