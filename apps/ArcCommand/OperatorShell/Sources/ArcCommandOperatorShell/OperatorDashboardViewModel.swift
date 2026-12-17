import ArcCommandDesignSystem
import ArcCommandSDK
import Foundation
import Observation

@Observable
@MainActor
public final class OperatorDashboardViewModel {
    public let sessionStore: ArcSessionStateStore
    public let directoryStore: ArcDirectoryStore
    public var coordinator: ArcSessionCoordinator?
    public var hub: MockArcCommandHub?

    public var scanState: ArcScanState = .stopped
    public let monitorController = ArcMonitorController()
    public var listenVolume: Double = 0.72
    public let historyStore: ArcTransmissionHistoryStore
    public let topologyController = ArcTopologyController()

    public var topologyRows: [ArcTopologyListRow] {
        OperatorPresentation.topologyRows(from: topologyController.snapshot)
    }

    public var topologyMapAnnotations: [ArcTopologyMapAnnotation] {
        OperatorPresentation.topologyMapAnnotations(from: topologyController.snapshot)
    }
    public let diagnosticsCollector: ArcDiagnosticsCollector

    public var activityEvents: [OperatorActivityEvent] {
        OperatorPresentation.activityStrip(
            from: historyStore.orderedRecords(),
            limit: 12,
            now: now()
        )
    }
    public var activeSpeaker: SpeakerIdentity?
    public var activeSpeakerChannelID: String?
    public var destinationError: String?
    public var showsLabBanner: Bool = true
    public var isPttHeld: Bool = false
    public var workspaceController: ArcWorkspaceController?
    public var transmitRestoreHint: String?
    public var workspaceStatusMessage: String?

    private let now: @Sendable () -> Date
    private var hubPumpTask: Task<Void, Never>?

    public init(
        sessionStore: ArcSessionStateStore = ArcSessionStateStore(),
        directoryStore: ArcDirectoryStore = ArcDirectoryStore(),
        historyStore: ArcTransmissionHistoryStore = ArcTransmissionHistoryStore(),
        diagnosticsCollector: ArcDiagnosticsCollector = ArcDiagnosticsCollector(),
        now: @escaping @Sendable () -> Date = { Date() }
    ) {
        self.sessionStore = sessionStore
        self.directoryStore = directoryStore
        self.historyStore = historyStore
        self.diagnosticsCollector = diagnosticsCollector
        self.now = now
    }

    public var connectionQuality: ArcConnectionQualityPresentation.Summary {
        OperatorPresentation.connectionQuality(
            sessionSnapshot: sessionStore.snapshot,
            diagnostics: diagnosticsCollector.snapshot,
            sessionMode: sessionMode,
            now: now()
        )
    }

    public func attachLabSession(_ session: OperatorLabEnvironment.Session) {
        coordinator = session.coordinator
        hub = session.hub
        coordinator?.historyStore = historyStore
        coordinator?.topologyController = topologyController
        topologyController.bind(directoryStore: directoryStore)
        if let telemetry = session.hub.hubTopologyTelemetry(now: now()) {
            topologyController.applyHubTelemetry(telemetry)
        }
        coordinator?.diagnosticsCollector = diagnosticsCollector
        monitorController.bind(directoryStore: directoryStore, coordinator: session.coordinator)
        if let profileID = session.coordinator.configuration.profileID {
            let store: ArcWorkspaceStore
            if let fileStore = try? ArcWorkspaceStoreFactory.makeFileStoreInApplicationSupport() {
                store = fileStore
            } else {
                store = InMemoryArcWorkspaceStore()
            }
            workspaceController = ArcWorkspaceController(networkProfileID: profileID, store: store)
            try? workspaceController?.reloadFromDisk()
        }
        hubPumpTask?.cancel()
        hubPumpTask = Task { [weak self] in
            guard let self, let hub = self.hub else { return }
            while !Task.isCancelled {
                try? await hub.runOnce(now: self.now())
                try? await self.coordinator?.ingestInbound()
                if self.monitorController.scanStateLabel == "scanning" {
                    await self.monitorController.tickScan()
                }
                try? await Task.sleep(for: .milliseconds(5))
            }
        }
    }

    public var sessionMode: OperatorPresentation.SessionMode {
        OperatorPresentation.sessionMode(
            phase: sessionStore.snapshot.phase,
            sessionScopes: sessionStore.snapshot.sessionScopes
        )
    }

    public var isReceiveOnly: Bool { sessionMode == .receiveOnly }

    public var transmitDestinationLabel: String? {
        guard let id = directoryStore.transmitChannelID else { return nil }
        return directoryStore.channels[id]?.label
    }

    public var destinationBlocked: Bool {
        guard let id = directoryStore.transmitChannelID else { return true }
        return directoryStore.transmitFailure(for: id, now: now()) != nil
    }

    public var pttPhase: ArcPTTPhase {
        OperatorPresentation.pttPhase(
            connectionPhase: sessionStore.snapshot.phase,
            presentation: sessionStore.snapshot.ptt,
            isReceiveOnly: isReceiveOnly,
            hasTransmitDestination: directoryStore.transmitChannelID != nil,
            destinationBlocked: destinationBlocked
        )
    }

    public var channelRows: [ArcChannelFixture] {
        directoryStore.channels.values
            .sorted { $0.label < $1.label }
            .map { ref in
                let activity = OperatorPresentation.localActivity(
                    ptt: sessionStore.snapshot.ptt,
                    channelID: directoryStore.transmitChannelID,
                    activeSpeakerChannelID: activeSpeakerChannelID
                )
                return OperatorPresentation.channelFixture(
                    ref: ref,
                    isMonitor: directoryStore.monitorChannelIDs.contains(ref.channelID),
                    isTransmitDestination: directoryStore.transmitChannelID == ref.channelID,
                    activity: ref.channelID == activeSpeakerChannelID ? .receiving : activity
                )
            }
    }

    public func isFavoriteChannel(_ channelID: String) -> Bool {
        workspaceController?.isFavorite(channelID) ?? false
    }

    public func channelMonitorVolume(_ channelID: String) -> Float {
        monitorController.session.channelGains[channelID]?.volume ?? 1
    }

    public func channelMonitorMuted(_ channelID: String) -> Bool {
        monitorController.session.channelGains[channelID]?.isMuted ?? false
    }

    public func toggleFavoriteChannel(_ channelID: String) {
        workspaceStatusMessage = nil
        do {
            _ = try workspaceController?.toggleFavorite(channelID)
        } catch {
            workspaceStatusMessage = "Favorite limit reached for this network."
        }
    }

    public func setChannelMonitorVolume(_ channelID: String, volume: Float) {
        monitorController.setChannelVolume(channelID, volume: volume)
    }

    public func setChannelMonitorMuted(_ channelID: String, muted: Bool) {
        monitorController.setChannelMuted(channelID, muted: muted)
    }

    public func saveLabWorkspace(name: String = "Operator") async {
        workspaceStatusMessage = nil
        transmitRestoreHint = nil
        guard let workspaceController else {
            workspaceStatusMessage = "No network profile for workspace storage."
            return
        }
        do {
            let layout = ArcWorkspaceDashboardLayout(
                listenVolume: listenVolume,
                scanPresentation: scanState.label
            )
            _ = try workspaceController.captureNamedWorkspace(
                name: name,
                session: monitorController.session,
                layout: layout,
                rememberedTransmitChannelID: directoryStore.transmitChannelID
            )
            workspaceStatusMessage = "Workspace \"\(name)\" saved."
        } catch {
            workspaceStatusMessage = "Could not save workspace."
        }
    }

    public func restoreLabWorkspace(named name: String = "Operator") async {
        workspaceStatusMessage = nil
        transmitRestoreHint = nil
        guard let workspaceController else {
            workspaceStatusMessage = "No network profile for workspace storage."
            return
        }
        guard let workspace = workspaceController.namedWorkspaces.first(where: { $0.name == name }) else {
            workspaceStatusMessage = "Workspace \"\(name)\" not found."
            return
        }
        do {
            let result = try await workspaceController.restoreNamedWorkspace(
                id: workspace.id,
                context: ArcWorkspaceChannelContext.from(directory: directoryStore),
                directory: directoryStore,
                monitor: monitorController,
                now: now()
            )
            if let volume = result.appliedSnapshot.layout.listenVolume {
                listenVolume = volume
            }
            scanState = OperatorPresentation.scanState(from: monitorController.session)
            if let hint = result.transmitHintChannelID,
               let label = directoryStore.channels[hint]?.label
            {
                transmitRestoreHint = "Previous TX destination was \(label). Select it again to transmit."
            }
            workspaceStatusMessage = "Workspace \"\(name)\" restored (TX not changed)."
        } catch {
            workspaceStatusMessage = "Could not restore workspace."
        }
    }

    public func connectLab() async {
        guard let coordinator, let hub else { return }
        destinationError = nil
        let instant = now()
        do {
            try await OperatorLabEnvironment.connectMockHub(
                session: OperatorLabEnvironment.Session(
                    coordinator: coordinator,
                    hub: hub,
                    sessionStore: sessionStore,
                    directoryStore: directoryStore
                ),
                now: instant
            )
            if let welcome = sessionStore.snapshot.welcome {
                monitorController.applyHubCapabilities(welcome.capabilities)
            }
            if directoryStore.channels.isEmpty {
                try? await coordinator.subscribeDirectory()
                try await OperatorLabEnvironment.pumpHub(
                    hub,
                    coordinator: coordinator,
                    until: { !self.directoryStore.channels.isEmpty },
                    now: instant
                )
            }
            if directoryStore.transmitChannelID == nil,
               let first = directoryStore.channels.values.sorted(by: { $0.channelID < $1.channelID }).first?.channelID
            {
                _ = await coordinator.setTransmitDestination(first)
            }
            seedLabSpeakerIfNeeded()
        } catch {
            destinationError = error.localizedDescription
        }
    }

    public func disconnectLab() async {
        hubPumpTask?.cancel()
        await coordinator?.disconnect()
        topologyController.clear()
        hub = nil
        coordinator = nil
    }

    public func toggleMonitor(_ channelID: String) async {
        destinationError = nil
        await monitorController.toggleMonitor(channelID)
        if let refusal = monitorController.lastTelemetry.lastRefusal,
           refusal.channelID == channelID
        {
            destinationError = refusal.reason?.rawValue ?? "monitor.denied"
        }
    }

    public func selectTransmitDestination(_ channelID: String) async {
        destinationError = nil
        if let failure = await coordinator?.setTransmitDestination(channelID) {
            destinationError = failure.operatorMessage
            return
        }
        if directoryStore.transmitChannelID != channelID {
            destinationError = "Could not retarget transmit — selection unchanged."
        }
    }

    public func toggleScan() async {
        let order = directoryStore.channels.keys.sorted()
        guard !order.isEmpty else {
            scanState = .stopped
            return
        }
        switch scanState {
        case .stopped:
            let priorities = directoryStore.transmitChannelID.map { Set([$0]) } ?? []
            if priorities.isEmpty {
                await monitorController.setMode(.traditionalScan(ScanPlan(channelOrder: order)))
            } else {
                await monitorController.setMode(.priorityScan(ScanPlan(channelOrder: order), priorityChannelIDs: priorities))
            }
            scanState = .scanning
        case .scanning:
            await monitorController.setScanPaused(true)
            scanState = .paused
        case .paused:
            await monitorController.setMode(.idle)
            scanState = .stopped
        }
    }

    public func pttPressBegan() async {
        guard !isReceiveOnly else { return }
        guard let channelID = directoryStore.transmitChannelID else {
            destinationError = "Choose a transmit destination before PTT."
            return
        }
        guard !destinationBlocked else {
            destinationError = "Transmit destination is stale or unavailable."
            return
        }
        isPttHeld = true
        guard case .idle = sessionStore.snapshot.ptt else { return }
        do {
            try await coordinator?.requestPTT(
                channelID: channelID,
                idempotencyKey: "ptt-\(channelID)-\(now().timeIntervalSince1970)",
                wireNonce: String(UUID().uuidString.prefix(16))
            )
        } catch ArcSessionError.directoryTransmitDenied(let failure) {
            destinationError = failure.operatorMessage
            isPttHeld = false
        } catch {
            destinationError = error.localizedDescription
            isPttHeld = false
        }
    }

    public func pttPressEnded() async {
        guard isPttHeld else { return }
        isPttHeld = false
        if case .granted(let grantID, _) = sessionStore.snapshot.ptt {
            try? await coordinator?.releasePTT(
                grantID: grantID,
                wireNonce: String(UUID().uuidString.prefix(16))
            )
        }
    }

    private func seedLabSpeakerIfNeeded() {
        guard activeSpeaker == nil else { return }
        activeSpeakerChannelID = "site_27175.main"
        let json = """
        {
          "speaker_ref": "speaker:site27175:rx:9f3a2b1c0d8e7f6a",
          "callsign": "K7GMR",
          "display_name": "Net Control",
          "source_site_id": "site_27175",
          "source_type": "local.rf",
          "verification": { "level": "site.attested", "verified_at": "2026-12-14T20:00:30Z" }
        }
        """
        activeSpeaker = try? ArcCommandMessageCodec.jsonDecoder.decode(
            SpeakerIdentity.self,
            from: Data(json.utf8)
        )
    }
}

extension ArcDirectorySelectionFailure {
    fileprivate var operatorMessage: String {
        switch self {
        case .notInDirectory: return "Channel is not in the directory."
        case .unknownChannel: return "Unknown channel."
        case .destinationOffline: return "Transmit destination is offline."
        case .destinationStale: return "Transmit destination is stale — refresh or pick another channel."
        case .transmitNotPermitted: return "PTT is not allowed on this channel."
        case .destinationUnknown: return "Transmit destination state is unknown."
        }
    }
}