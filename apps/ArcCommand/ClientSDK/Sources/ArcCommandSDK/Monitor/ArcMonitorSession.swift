import Foundation

/// In-memory monitor/scan state machine (lab). Never reads or writes TX destination (#532).
public struct ArcMonitorSession: Sendable {
    public var capabilities: ArcHubMonitorCapabilities
    public var mode: ArcMonitorMode
    public var manualMonitorIDs: Set<String>
    public var channelGains: [String: ChannelMonitorGain]
    public var scanIndex: Int
    public var scanFocusChannelID: String?
    public var scanPaused: Bool
    public var activeSpeakers: [MonitorSpeakerActivity]
    public var lastAdmission: MonitorAdmissionEvent?
    public var scanLastAdvanceMonotonic: TimeInterval
    public var scanHangUntilMonotonic: TimeInterval?

    public init(capabilities: ArcHubMonitorCapabilities = .labDefault) {
        self.capabilities = capabilities
        self.mode = .idle
        self.manualMonitorIDs = []
        self.channelGains = [:]
        self.scanIndex = 0
        self.scanFocusChannelID = nil
        self.scanPaused = false
        self.activeSpeakers = []
        self.lastAdmission = nil
        self.scanLastAdvanceMonotonic = 0
        self.scanHangUntilMonotonic = nil
    }

    public var priorityChannelIDs: Set<String> {
        if case .priorityScan(_, let priorities) = mode { return priorities }
        return []
    }

    public var scanPlan: ScanPlan? {
        switch mode {
        case .traditionalScan(let plan), .priorityScan(let plan, _): return plan
        default: return nil
        }
    }

    public var publishableMonitorIDs: Set<String> {
        ArcMonitorPolicy.publishableMonitorIDs(
            mode: mode,
            scanFocusChannelID: scanFocusChannelID,
            manualMonitorIDs: manualMonitorIDs,
            scanPaused: scanPaused
        )
    }

    public var audioLayout: MonitorAudioLayout {
        ArcMonitorPolicy.effectiveAudioLayout(
            mode: mode,
            capabilities: capabilities,
            monitorIDs: publishableMonitorIDs,
            activeSpeakers: activeSpeakers,
            priorityChannelIDs: priorityChannelIDs,
            scanOrder: scanPlan?.channelOrder ?? []
        )
    }

    public func telemetry(modeLabel: String? = nil) -> MonitorScanTelemetry {
        MonitorScanTelemetry(
            modeLabel: modeLabel ?? defaultModeLabel(),
            focusChannelID: scanFocusChannelID,
            audioLayout: audioLayout,
            admittedMonitorCount: manualMonitorIDs.count,
            lastRefusal: lastAdmission.flatMap { $0.admitted ? nil : $0 }
        )
    }

    public mutating func applyCapabilities(_ caps: ArcHubMonitorCapabilities) {
        capabilities = caps
        manualMonitorIDs = Set(
            manualMonitorIDs.sorted().prefix(caps.maxConcurrentAudioChannels)
        )
    }

    public mutating func setMode(_ newMode: ArcMonitorMode) {
        mode = newMode
        scanIndex = 0
        scanFocusChannelID = nil
        scanPaused = false
        scanHangUntilMonotonic = nil
        scanLastAdvanceMonotonic = 0
        switch newMode {
        case .singleChannel(let id):
            manualMonitorIDs.insert(id)
        case .visualOnly(let ids):
            manualMonitorIDs.formUnion(ids)
        default:
            break
        }
    }

    public mutating func setScanPaused(_ paused: Bool) {
        scanPaused = paused
    }

    public mutating func toggleMonitor(
        channelID: String,
        knownChannelIDs: Set<String>
    ) {
        if manualMonitorIDs.contains(channelID) {
            manualMonitorIDs.remove(channelID)
            lastAdmission = MonitorAdmissionEvent(channelID: channelID, admitted: true)
            return
        }
        let event = ArcMonitorPolicy.admitMonitorChannel(
            channelID: channelID,
            currentMonitorIDs: manualMonitorIDs,
            knownChannelIDs: knownChannelIDs,
            capabilities: capabilities
        )
        lastAdmission = event
        if event.admitted {
            manualMonitorIDs.insert(channelID)
        }
    }

    public mutating func setChannelVolume(_ channelID: String, volume: Float) {
        var gain = channelGains[channelID] ?? ChannelMonitorGain()
        gain.volume = volume
        channelGains[channelID] = gain
    }

    public mutating func setChannelMuted(_ channelID: String, muted: Bool) {
        var gain = channelGains[channelID] ?? ChannelMonitorGain()
        gain.isMuted = muted
        channelGains[channelID] = gain
    }

    public mutating func applySpeakerActivities(_ activities: [MonitorSpeakerActivity]) {
        activeSpeakers = activities
    }

    public mutating func advanceScan(nowMonotonic: TimeInterval) {
        guard !scanPaused else { return }
        switch mode {
        case .traditionalScan(let plan):
            let idx = scanIndex % max(plan.channelOrder.count, 1)
            if plan.channelOrder.isEmpty { scanFocusChannelID = nil; return }
            if let hang = scanHangUntilMonotonic, nowMonotonic < hang {
                scanFocusChannelID = plan.channelOrder[idx]
                return
            }
            if nowMonotonic - scanLastAdvanceMonotonic >= plan.dwellSeconds {
                scanIndex = (idx + 1) % plan.channelOrder.count
                scanLastAdvanceMonotonic = nowMonotonic
                scanHangUntilMonotonic = nil
            }
            scanFocusChannelID = plan.channelOrder[scanIndex % plan.channelOrder.count]
        case .priorityScan(let plan, let priorities):
            let result = ArcMonitorPolicy.priorityScanFocusChannel(
                plan: plan,
                priorityChannelIDs: priorities,
                activeSpeakers: activeSpeakers,
                scanIndex: scanIndex,
                nowMonotonic: nowMonotonic,
                lastAdvanceMonotonic: scanLastAdvanceMonotonic,
                hangUntilMonotonic: scanHangUntilMonotonic
            )
            scanIndex = result.index
            scanFocusChannelID = result.focus
            scanHangUntilMonotonic = result.hangUntil
            if result.hangUntil == nil, nowMonotonic - scanLastAdvanceMonotonic >= plan.dwellSeconds {
                scanLastAdvanceMonotonic = nowMonotonic
            }
        default:
            break
        }
    }

    private func defaultModeLabel() -> String {
        switch mode {
        case .idle: return "idle"
        case .singleChannel: return "single"
        case .traditionalScan: return scanPaused ? "scan_paused" : "scan"
        case .priorityScan: return scanPaused ? "priority_scan_paused" : "priority_scan"
        case .visualOnly: return "visual_only"
        }
    }
}