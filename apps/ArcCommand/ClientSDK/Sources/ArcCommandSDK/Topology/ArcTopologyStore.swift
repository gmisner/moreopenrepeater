import Foundation
import Observation

@Observable
@MainActor
public final class ArcTopologyStore {
    public private(set) var snapshot: ArcTopologySnapshot = ArcTopologySnapshot()
    public private(set) var presenceRows: [SitePresenceRow] = []
    public private(set) var hubTelemetry: ArcHubTopologyTelemetry?
    public var allowedSiteIDs: Set<String>?
    var derivesReadScopeFromDirectory = false

    private weak var directoryStore: ArcDirectoryStore?
    public var now: @Sendable () -> Date = { Date() }

    public init() {}

    public func bind(directoryStore: ArcDirectoryStore) {
        self.directoryStore = directoryStore
    }

    public func applyHubTelemetry(_ telemetry: ArcHubTopologyTelemetry) {
        hubTelemetry = telemetry
        rebuild()
    }

    public func clearHubTelemetry() {
        hubTelemetry = nil
        rebuild()
    }

    public func clear() {
        hubTelemetry = nil
        presenceRows = []
        allowedSiteIDs = nil
        derivesReadScopeFromDirectory = false
        directoryStore = nil
        snapshot = ArcTopologySnapshot()
    }

    public func applySitePresence(_ batch: SitePresenceBatch) {
        var bySite: [String: SitePresenceRow] = Dictionary(uniqueKeysWithValues: presenceRows.map { ($0.siteID, $0) })
        for row in batch.rows {
            bySite[row.siteID] = row
        }
        presenceRows = bySite.values.sorted { $0.siteID < $1.siteID }
        rebuild()
    }

    public func refresh(now: Date) {
        directoryStore?.refreshDerivedStates(now: now)
        rebuild(now: now)
    }

    public func rebuild(now: Date? = nil) {
        let tick = now ?? self.now()
        guard let directoryStore else {
            snapshot = ArcTopologySnapshot()
            return
        }
        if derivesReadScopeFromDirectory {
            allowedSiteIDs = ArcDirectoryPolicy.authorizedReadSiteIDs(channels: directoryStore.channels.values)
        }
        snapshot = ArcTopologyPolicy.buildSnapshot(
            channels: directoryStore.channels,
            presenceRows: presenceRows,
            telemetry: hubTelemetry,
            allowedSiteIDs: allowedSiteIDs,
            now: tick,
            policy: directoryStore.freshnessPolicy
        )
    }
}