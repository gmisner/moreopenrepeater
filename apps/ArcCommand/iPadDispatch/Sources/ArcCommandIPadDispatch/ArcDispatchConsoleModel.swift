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
    public let historyStore: ArcTransmissionHistoryStore
    public let diagnosticsCollector: ArcDiagnosticsCollector
    public let monitorController: ArcMonitorController
    public let topologyController: ArcTopologyController
    public var workspaceController: ArcWorkspaceController?
    public var transmitRestoreHint: String?

    private let timelineCapacity: Int

    public var activityTimeline: [ArcActivityTimelineEntry] {
        ArcDispatchPresentation.activityTimeline(
            from: historyStore.orderedRecords(),
            limit: timelineCapacity
        )
    }

    public init(
        sessionStore: ArcSessionStateStore,
        directoryStore: ArcDirectoryStore,
        historyStore: ArcTransmissionHistoryStore = ArcTransmissionHistoryStore(),
        diagnosticsCollector: ArcDiagnosticsCollector = ArcDiagnosticsCollector(),
        layout: ArcDispatchLayoutConfiguration = .default,
        hubLinkStale: Bool = false,
        observedActivities: [String: ArcRadioActivity] = [:],
        timelineCapacity: Int = 24,
        monitorController: ArcMonitorController = ArcMonitorController(),
        topologyController: ArcTopologyController = ArcTopologyController()
    ) {
        self.sessionStore = sessionStore
        self.directoryStore = directoryStore
        self.historyStore = historyStore
        self.diagnosticsCollector = diagnosticsCollector
        self.layout = layout
        self.hubLinkStale = hubLinkStale
        self.observedActivities = observedActivities
        self.timelineCapacity = timelineCapacity
        self.monitorController = monitorController
        self.topologyController = topologyController
        self.monitorController.bind(directoryStore: directoryStore, coordinator: nil)
        self.topologyController.bind(directoryStore: directoryStore)
    }

    public func bindSessionCoordinator(_ coordinator: ArcSessionCoordinator?) {
        monitorController.bind(directoryStore: directoryStore, coordinator: coordinator)
        coordinator?.historyStore = historyStore
        coordinator?.topologyController = topologyController
        coordinator?.diagnosticsCollector = diagnosticsCollector
    }

    public var topologyRows: [ArcTopologyListRow] {
        ArcDispatchPresentation.topologyRows(from: topologyController.snapshot)
    }

    public func connectionQuality(now: Date = Date()) -> ArcConnectionQualityPresentation.Summary {
        ArcDispatchPresentation.connectionQuality(
            snapshot: sessionStore.snapshot,
            diagnostics: diagnosticsCollector.snapshot,
            hubStale: hubLinkStale,
            now: now
        )
    }

    public func applyHubMonitorCapabilities(_ capabilityStrings: [String]) {
        monitorController.applyHubCapabilities(capabilityStrings)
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
        await monitorController.toggleMonitor(channelID)
    }

    public func setVisualOnlyMonitoring(channelIDs: Set<String>) async {
        await monitorController.setMode(.visualOnly(channelIDs))
    }

    @discardableResult
    public func selectTransmitDestination(_ channelID: String?, now: Date) -> ArcDirectorySelectionFailure? {
        directoryStore.setTransmitDestination(channelID, now: now)
    }

    private func appendTimelineIfNeeded(channelID: String, activity: ArcRadioActivity) {
        guard activity != .idle else { return }
        let label = directoryStore.channels[channelID]?.label
        let labActivity: ArcLabRadioActivity = {
            switch activity {
            case .idle: return .idle
            case .receiving: return .receiving
            case .transmittingConfirmed: return .transmittingConfirmed
            }
        }()
        historyStore.ingestLabActivity(
            channelID: channelID,
            channelLabel: label,
            activity: labActivity,
            now: Date()
        )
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