import ArcCommandDesignSystem
import ArcCommandSDK
import Foundation
import Observation

/// Lab dispatch console state: explicit TX destination, monitor taps, multi-channel activity (#528).
@Observable
@MainActor
public final class ArcDispatchConsoleModel {
    public let sessionStore: ArcSessionStateStore
    public let directoryStore: ArcDirectoryStore
    public var layout: ArcDispatchLayoutConfiguration
    public var selectedSidebarChannelID: String?
    public var hubLinkStale: Bool
    public private(set) var observedActivities: [String: ArcRadioActivity]
    public private(set) var activityTimeline: [ArcActivityTimelineEntry]

    private let timelineCapacity: Int

    public init(
        sessionStore: ArcSessionStateStore,
        directoryStore: ArcDirectoryStore,
        layout: ArcDispatchLayoutConfiguration = .default,
        hubLinkStale: Bool = false,
        observedActivities: [String: ArcRadioActivity] = [:],
        activityTimeline: [ArcActivityTimelineEntry] = [],
        timelineCapacity: Int = 24
    ) {
        self.sessionStore = sessionStore
        self.directoryStore = directoryStore
        self.layout = layout
        self.hubLinkStale = hubLinkStale
        self.observedActivities = observedActivities
        self.activityTimeline = activityTimeline
        self.timelineCapacity = timelineCapacity
    }

    public var sessionSnapshot: ArcSessionSnapshot {
        sessionStore.snapshot
    }

    public var sortedChannels: [ChannelRef] {
        directoryStore.channels.values.sorted { $0.label.localizedCaseInsensitiveCompare($1.label) == .orderedAscending }
    }

    public func channelFixtures() -> [ArcChannelFixture] {
        let snapshot = sessionStore.snapshot
        let transmitID = directoryStore.transmitChannelID
        let monitorIDs = directoryStore.monitorChannelIDs
        return sortedChannels.map { ref in
            let observed = observedActivities[ref.channelID] ?? .idle
            let activity = ArcDispatchPresentation.tileActivity(
                channelID: ref.channelID,
                observedActivity: observed,
                ptt: snapshot.ptt,
                transmitChannelID: transmitID
            )
            return ArcDispatchPresentation.channelFixture(
                ref: ref,
                frequencyLabel: ArcDispatchPresentation.frequencyLabel(for: ref),
                activity: activity,
                monitorIDs: monitorIDs,
                transmitChannelID: transmitID,
                selectedChannelID: selectedSidebarChannelID
            )
        }
    }

    public func pttPhase() -> ArcPTTPhase {
        ArcDispatchPresentation.pttPhase(snapshot: sessionStore.snapshot, hubStale: hubLinkStale)
    }

    public func networkHealth() -> ArcNetworkHealth {
        ArcDispatchPresentation.networkHealth(snapshot: sessionStore.snapshot, hubStale: hubLinkStale)
    }

    public func transmitDestinationLabel() -> String? {
        guard let id = directoryStore.transmitChannelID else { return nil }
        return directoryStore.channels[id]?.label
    }

    public func setObservedActivity(_ activity: ArcRadioActivity, for channelID: String) {
        observedActivities[channelID] = activity
        appendTimelineIfNeeded(channelID: channelID, activity: activity)
    }

    public func applyLabFixtureEvents(_ events: [ArcDispatchLabActivityEvent]) {
        for event in events {
            setObservedActivity(event.activity, for: event.channelID)
        }
    }

    public func toggleMonitor(channelID: String) async {
        var ids = directoryStore.monitorChannelIDs
        if ids.contains(channelID) {
            ids.remove(channelID)
        } else {
            ids.insert(channelID)
        }
        directoryStore.setMonitorChannelIDs(ids)
    }

    @discardableResult
    public func selectTransmitDestination(_ channelID: String?, now: Date) -> ArcDirectorySelectionFailure? {
        directoryStore.setTransmitDestination(channelID, now: now)
    }

    private func appendTimelineIfNeeded(channelID: String, activity: ArcRadioActivity) {
        guard activity != .idle else { return }
        guard let label = directoryStore.channels[channelID]?.label else { return }
        let summary: String
        switch activity {
        case .idle: return
        case .receiving: summary = "Receiving"
        case .transmittingConfirmed: summary = "Transmit confirmed"
        }
        let entry = ArcActivityTimelineEntry(
            id: UUID().uuidString,
            channelName: label,
            summary: summary,
            occurredAt: Date(),
            activity: activity
        )
        activityTimeline.insert(entry, at: 0)
        if activityTimeline.count > timelineCapacity {
            activityTimeline.removeLast(activityTimeline.count - timelineCapacity)
        }
    }
}

public struct ArcDispatchLabActivityEvent: Sendable, Equatable {
    public var channelID: String
    public var activity: ArcRadioActivity

    public init(channelID: String, activity: ArcRadioActivity) {
        self.channelID = channelID
        self.activity = activity
    }
}