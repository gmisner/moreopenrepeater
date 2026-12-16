import Foundation
import Observation

/// Bridges monitor/scan policy to directory + hub presence (#532). **Never** changes TX destination.
@Observable
@MainActor
public final class ArcMonitorController {
    public private(set) var session: ArcMonitorSession
    public private(set) var lastTelemetry: MonitorScanTelemetry

    private weak var directoryStore: ArcDirectoryStore?
    private weak var coordinator: ArcSessionCoordinator?

    public init(session: ArcMonitorSession = ArcMonitorSession()) {
        self.session = session
        self.lastTelemetry = session.telemetry()
    }

    public func bind(directoryStore: ArcDirectoryStore, coordinator: ArcSessionCoordinator?) {
        self.directoryStore = directoryStore
        self.coordinator = coordinator
    }

    public func applyHubCapabilities(_ capabilityStrings: [String]) {
        session.applyCapabilities(ArcHubMonitorCapabilities.parse(capabilityStrings))
        refreshTelemetry()
    }

    public func setMode(_ mode: ArcMonitorMode) async {
        session.setMode(mode)
        await syncMonitorSelectionPreservingTransmit()
    }

    public func setScanPaused(_ paused: Bool) async {
        session.setScanPaused(paused)
        await syncMonitorSelectionPreservingTransmit()
    }

    public func toggleMonitor(_ channelID: String) async {
        let known: Set<String> = directoryStore.map { Set($0.channels.keys) } ?? []
        session.toggleMonitor(channelID: channelID, knownChannelIDs: known)
        await syncMonitorSelectionPreservingTransmit()
    }

    public func setChannelVolume(_ channelID: String, volume: Float) {
        session.setChannelVolume(channelID, volume: volume)
        refreshTelemetry()
    }

    public func setChannelMuted(_ channelID: String, muted: Bool) {
        session.setChannelMuted(channelID, muted: muted)
        refreshTelemetry()
    }

    public func applySpeakerActivities(_ activities: [MonitorSpeakerActivity]) async {
        session.applySpeakerActivities(activities)
        session.advanceScan(nowMonotonic: ProcessInfo.processInfo.systemUptime)
        await syncMonitorSelectionPreservingTransmit()
    }

    public func tickScan(nowMonotonic: TimeInterval = ProcessInfo.processInfo.systemUptime) async {
        session.advanceScan(nowMonotonic: nowMonotonic)
        await syncMonitorSelectionPreservingTransmit()
    }

    public var scanStateLabel: String {
        switch session.mode {
        case .idle:
            return "stopped"
        case .traditionalScan, .priorityScan:
            return session.scanPaused ? "paused" : "scanning"
        default:
            return "stopped"
        }
    }

    private func refreshTelemetry() {
        lastTelemetry = session.telemetry()
    }

    /// Apply restored monitor session state without changing TX destination (#534).
    public func applyWorkspaceMonitorSession(_ restored: ArcMonitorSession) async {
        session = restored
        refreshTelemetry()
        await syncMonitorSelectionPreservingTransmit()
    }

    private func syncMonitorSelectionPreservingTransmit() async {
        guard let directoryStore else {
            refreshTelemetry()
            return
        }
        let transmitBefore = directoryStore.transmitChannelID
        let ids = session.publishableMonitorIDs
        directoryStore.setMonitorChannelIDs(ids)
        guard ArcMonitorPolicy.transmitDestinationPreserved(before: transmitBefore, after: directoryStore.transmitChannelID) else {
            directoryStore.setTransmitDestination(transmitBefore, now: Date())
            refreshTelemetry()
            return
        }
        do {
            try await coordinator?.updateMonitorSelection(ids)
        } catch {
            directoryStore.setMonitorChannelIDs(ids)
        }
        refreshTelemetry()
    }
}