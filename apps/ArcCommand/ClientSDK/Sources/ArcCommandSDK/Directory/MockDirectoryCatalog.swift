import Foundation

/// Lab channel rows for `MockArcCommandHub` (not on the wire).
public enum MockDirectoryCatalog {
    public static func defaultChannels(
        siteIDs: [String],
        hubID: String,
        now: Date
    ) -> [ChannelRef] {
        var rows: [ChannelRef] = []
        if siteIDs.contains("site_27175") {
            rows.append(
                ChannelRef(
                    channelID: "site_27175.main",
                    siteID: "site_27175",
                    label: "W7DAM 447.725 MHz FM",
                    talkgroupID: 1,
                    serviceClass: .amateur,
                    pttAllowed: true,
                    state: .online,
                    lastSeenAt: now
                )
            )
            rows.append(
                ChannelRef(
                    channelID: "site_27175.ip",
                    siteID: "site_27175",
                    label: "W7DAM IP bridge",
                    talkgroupID: 2,
                    serviceClass: .amateur,
                    pttAllowed: true,
                    state: .online,
                    lastSeenAt: now
                )
            )
        }
        if siteIDs.contains("site_1999") {
            rows.append(
                ChannelRef(
                    channelID: "site_1999.main",
                    siteID: "site_1999",
                    label: "N7ABC GMRS TG 312",
                    talkgroupID: 312,
                    serviceClass: .gmrs,
                    pttAllowed: true,
                    state: .online,
                    lastSeenAt: now
                )
            )
        }
        if siteIDs.count > 1 {
            rows.append(
                ChannelRef(
                    channelID: "\(hubID).multisite_club",
                    siteID: hubID,
                    label: "Club net (multi-site)",
                    talkgroupID: 9001,
                    serviceClass: .amateur,
                    pttAllowed: true,
                    state: .online,
                    lastSeenAt: now
                )
            )
        }
        return rows
    }

    public static func applyScope(
        channels: [ChannelRef],
        allowedSites: Set<String>?
    ) -> [ChannelRef] {
        channels.map { ref in
            var next = ref
            guard let allowedSites else {
                next.pttAllowed = false
                return next
            }
            if ref.siteID.hasPrefix("site_") {
                next.pttAllowed = ref.pttAllowed && allowedSites.contains(ref.siteID)
            } else {
                // Hub-scoped aggregate row: PTT when operator holds any member site scope.
                next.pttAllowed = ref.pttAllowed && !allowedSites.isEmpty
            }
            return next
        }
    }

    public static func filterVisible(
        channels: [ChannelRef],
        allowedSites: Set<String>?
    ) -> [ChannelRef] {
        guard let allowedSites else { return channels }
        return channels.filter { ref in
            if allowedSites.contains(ref.siteID) { return true }
            return !ref.siteID.hasPrefix("site_")
        }
    }
}