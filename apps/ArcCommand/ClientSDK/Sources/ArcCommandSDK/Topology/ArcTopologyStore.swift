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
    private(set) var awaitingFreshDirectory = false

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

    /// Wipes topology data and holds the snapshot empty until a fresh directory snapshot
    /// releases it (logout, disconnect, Hub switch, permission change). Keeps the directory
    /// binding so a reconnect recovers; an explicit (non-derived) read scope resets to deny.
    public func clear() {
        hubTelemetry = nil
        presenceRows = []
        if !derivesReadScopeFromDirectory {
            allowedSiteIDs = nil
        }
        awaitingFreshDirectory = true
        snapshot = ArcTopologySnapshot()
    }

    public func releaseFreshDirectoryHold() {
        awaitingFreshDirectory = false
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
        guard let directoryStore, !awaitingFreshDirectory else {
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