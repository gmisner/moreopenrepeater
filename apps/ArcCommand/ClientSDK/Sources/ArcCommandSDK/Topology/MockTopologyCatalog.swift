import Foundation

/// Lab peer links and published coordinates for mock Hub telemetry (#536).
public enum MockTopologyCatalog {
    public static func defaultTelemetry(siteIDs: [String], now: Date) -> ArcHubTopologyTelemetry {
        var peers: [ArcTopologyPeerRow] = []
        var coords: [ArcPublishedSiteCoordinate] = []

        if siteIDs.contains("site_27175") {
            coords.append(
                ArcPublishedSiteCoordinate(
                    siteID: "site_27175",
                    latitude: 33.4484,
                    longitude: -112.074,
                    displayLabel: "W7DAM"
                )
            )
        }
        if siteIDs.contains("site_1999") {
            coords.append(
                ArcPublishedSiteCoordinate(
                    siteID: "site_1999",
                    latitude: 34.0522,
                    longitude: -118.2437,
                    displayLabel: "N7ABC"
                )
            )
        }
        if siteIDs.contains("site_27175"), siteIDs.contains("site_1999") {
            peers.append(
                ArcTopologyPeerRow(
                    peerID: "arc_peer_site27175_site1999",
                    localSiteID: "site_27175",
                    remoteSiteID: "site_1999",
                    remoteLabel: "N7ABC GMRS",
                    bridge: false,
                    state: .online,
                    lastSeenAt: now
                )
            )
        }

        return ArcHubTopologyTelemetry(peerLinks: peers, publishedCoordinates: coords, generatedAt: now)
    }
}