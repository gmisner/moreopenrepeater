import Foundation

public enum ArcCommandPolicy {
    private static let forbiddenAuthMethods: Set<String> = [
        "dashboard.token",
        "dashboard.session",
        "api.dashboard_bearer",
        "dashboard.bearer",
    ]

    public static func clientAuthMethodAllowed(_ method: String) -> Bool {
        let normalized = method.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        if forbiddenAuthMethods.contains(normalized) || normalized.hasPrefix("dashboard.") {
            return false
        }
        return ClientAuthMethod(rawValue: normalized) != nil
    }

    public static func isProtocolCompatible(client: ProtocolVersion, hub: ProtocolVersion) -> Bool {
        client.major == hub.major && client.minor <= hub.minor
    }

    public static func channelAllowsTxGrant(_ state: ChannelState) -> Bool {
        state == .online || state == .degraded
    }

    public static func channelStateFromLastSeen(
        lastSeenAt: Date,
        now: Date,
        policy: ChannelFreshnessPolicy = ChannelFreshnessPolicy(),
        disconnected: Bool = false
    ) -> ChannelState {
        if disconnected { return .offline }
        let age = now.timeIntervalSince(lastSeenAt)
        if age >= policy.offlineAfterSeconds { return .offline }
        if age >= policy.staleAfterSeconds { return .stale }
        return .online
    }

    public static func siteSessionAgeSeconds(lastUpdateMonotonic: TimeInterval, hubMonotonicNow: TimeInterval) -> TimeInterval {
        if lastUpdateMonotonic > hubMonotonicNow { return 0 }
        return hubMonotonicNow - lastUpdateMonotonic
    }

    public static func channelStateFromSiteSessionAge(
        ageSeconds: TimeInterval,
        policy: ChannelFreshnessPolicy = ChannelFreshnessPolicy(),
        disconnected: Bool = false
    ) -> ChannelState {
        if disconnected { return .offline }
        if ageSeconds >= policy.offlineAfterSeconds { return .offline }
        if ageSeconds >= policy.staleAfterSeconds { return .stale }
        return .online
    }

    public static func negotiateMedia(offer: MediaOffer, hubPrefers: [ClientCodec]) throws -> MediaProfile {
        for codec in hubPrefers where offer.codecs.contains(codec) {
            let rate: Int
            switch codec {
            case .opusWB, .lpcm16_16k: rate = 16_000
            default: rate = 8_000
            }
            return MediaProfile(
                codec: codec,
                frameMs: offer.frameMs,
                sampleRateHz: rate,
                mediaTransport: offer.mediaTransport
            )
        }
        throw ArcCommandNegotiationError.noCodecOverlap
    }

    public static func rejectQuicIfSelected(_ transport: MediaTransport) throws {
        if transport == .quicReserved {
            throw ArcCommandNegotiationError.quicNotSupported
        }
    }
}

public enum ArcCommandNegotiationError: Error, Equatable, Sendable {
    case noCodecOverlap
    case quicNotSupported
}