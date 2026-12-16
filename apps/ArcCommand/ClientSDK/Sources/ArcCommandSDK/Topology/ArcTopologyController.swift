import Foundation
import Observation

/// Aggregates directory, site presence, and hub topology telemetry for network map surfaces (#536).
@Observable
@MainActor
public final class ArcTopologyController {
    public let store: ArcTopologyStore
    public private(set) var lastRefreshAt: Date?

    private weak var directoryStore: ArcDirectoryStore?
    private var syncReadScopeFromDirectory = false

    public var now: @Sendable () -> Date {
        get { store.now }
        set { store.now = newValue }
    }

    public init(store: ArcTopologyStore = ArcTopologyStore()) {
        self.store = store
    }

    public func bind(directoryStore: ArcDirectoryStore, allowedSiteIDs: Set<String>? = nil) {
        self.directoryStore = directoryStore
        store.bind(directoryStore: directoryStore)
        store.releaseFreshDirectoryHold()
        if let allowedSiteIDs {
            syncReadScopeFromDirectory = false
            store.derivesReadScopeFromDirectory = false
            store.allowedSiteIDs = allowedSiteIDs
        } else {
            syncReadScopeFromDirectory = true
            store.derivesReadScopeFromDirectory = true
            store.allowedSiteIDs = ArcDirectoryPolicy.authorizedReadSiteIDs(channels: directoryStore.channels.values)
        }
        store.rebuild()
    }

    public func setAllowedSiteIDs(_ ids: Set<String>?) {
        store.releaseFreshDirectoryHold()
        syncReadScopeFromDirectory = false
        store.derivesReadScopeFromDirectory = false
        store.allowedSiteIDs = ids
        refresh()
    }

    /// Called when a fresh `directory.snapshot` arrives: releases the post-clear hold and
    /// re-derives the read scope from the directory.
    public func syncDirectoryReadScopeIfNeeded() {
        store.releaseFreshDirectoryHold()
        guard syncReadScopeFromDirectory, let directoryStore else { return }
        store.allowedSiteIDs = ArcDirectoryPolicy.authorizedReadSiteIDs(channels: directoryStore.channels.values)
    }

    public func clear() {
        store.clear()
        lastRefreshAt = nil
    }

    public func applyHubTelemetry(_ telemetry: ArcHubTopologyTelemetry) {
        store.applyHubTelemetry(telemetry)
        lastRefreshAt = telemetry.generatedAt
    }

    public func applySitePresence(_ batch: SitePresenceBatch) {
        store.applySitePresence(batch)
        lastRefreshAt = batch.header.emittedAt
    }

    public func refresh(now: Date? = nil) {
        let tick = now ?? store.now()
        store.refresh(now: tick)
        lastRefreshAt = tick
    }

    public var snapshot: ArcTopologySnapshot {
        store.snapshot
    }
}