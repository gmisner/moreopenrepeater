import Foundation

public enum ArcDirectorySelectionFailure: Equatable, Sendable {
    case unknownChannel
    case transmitNotPermitted
    case destinationStale
    case destinationOffline
    case destinationUnknown
    case notInDirectory
}

/// Client-side directory rules (wire shapes unchanged; uses `ChannelRef` + freshness policy).
public enum ArcDirectoryPolicy {
    public static func resolvedState(
        for ref: ChannelRef,
        now: Date,
        policy: ChannelFreshnessPolicy
    ) -> ChannelState {
        if let lastSeen = ref.lastSeenAt {
            return ArcCommandPolicy.channelStateFromLastSeen(
                lastSeenAt: lastSeen,
                now: now,
                policy: policy
            )
        }
        return ref.state
    }

    public static func channelAllowsNewTxGrant(
        ref: ChannelRef,
        now: Date,
        policy: ChannelFreshnessPolicy
    ) -> Bool {
        guard ref.pttAllowed else { return false }
        let state = resolvedState(for: ref, now: now, policy: policy)
        return ArcCommandPolicy.channelAllowsTxGrant(state)
    }

    public static func transmitFailure(
        ref: ChannelRef,
        now: Date,
        policy: ChannelFreshnessPolicy
    ) -> ArcDirectorySelectionFailure? {
        if !ref.pttAllowed { return .transmitNotPermitted }
        let state = resolvedState(for: ref, now: now, policy: policy)
        if ArcCommandPolicy.channelAllowsTxGrant(state) { return nil }
        switch state {
        case .offline: return .destinationOffline
        case .unknown: return .destinationUnknown
        case .stale: return .destinationStale
        default: return .transmitNotPermitted
        }
    }

    /// Best-effort parse of RF summary from hub `label` when frequency is not a separate wire field.
    public static func frequencySummary(fromLabel label: String) -> String? {
        let lower = label.lowercased()
        guard lower.contains("mhz") || lower.contains("khz") else { return nil }
        if let range = label.range(of: #"\d[\d.]*\s*(?:MHz|kHz)(?:\s+\w+)?"#, options: .regularExpression) {
            return String(label[range])
        }
        return nil
    }

    public static func isIPOnlyEndpoint(label: String, frequencySummary: String?) -> Bool {
        frequencySummary == nil && label.lowercased().contains("ip")
    }

    /// Site IDs the handset may read from the current Hub directory snapshot (not JWT PTT claims).
    public static func authorizedReadSiteIDs(channels: some Collection<ChannelRef>) -> Set<String> {
        Set(channels.map(\.siteID).filter { $0.hasPrefix("site_") })
    }
}