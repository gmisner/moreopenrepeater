import Foundation

/// Pure monitor/scan policy (#532). UI and coordinators call these; TX destination is never mutated here.
public enum ArcMonitorPolicy {
    public static func transmitDestinationPreserved(before: String?, after: String?) -> Bool {
        before == after
    }

    public static func publishableMonitorIDs(
        mode: ArcMonitorMode,
        scanFocusChannelID: String?,
        manualMonitorIDs: Set<String>,
        scanPaused: Bool
    ) -> Set<String> {
        switch mode {
        case .idle:
            return manualMonitorIDs
        case .singleChannel(let id):
            return manualMonitorIDs.union([id])
        case .traditionalScan(let plan), .priorityScan(let plan, _):
            if scanPaused { return manualMonitorIDs }
            if let focus = scanFocusChannelID {
                return manualMonitorIDs.union([focus])
            }
            if let first = plan.channelOrder.first {
                return manualMonitorIDs.union([first])
            }
            return manualMonitorIDs
        case .visualOnly(let ids):
            return manualMonitorIDs.union(ids)
        }
    }

    public static func admittedAudioChannelIDs(
        monitorIDs: Set<String>,
        capabilities: ArcHubMonitorCapabilities
    ) -> Set<String> {
        guard capabilities.multiMonitor else { return [] }
        if capabilities.mixedMultiStream {
            let sorted = monitorIDs.sorted()
            return Set(sorted.prefix(capabilities.maxConcurrentAudioChannels))
        }
        if monitorIDs.isEmpty { return [] }
        return Set([monitorIDs.sorted().first!])
    }

    public static func admitMonitorChannel(
        channelID: String,
        currentMonitorIDs: Set<String>,
        knownChannelIDs: Set<String>,
        capabilities: ArcHubMonitorCapabilities
    ) -> MonitorAdmissionEvent {
        guard capabilities.multiMonitor else {
            return MonitorAdmissionEvent(channelID: channelID, admitted: false, reason: .notMultiMonitorCapable)
        }
        guard knownChannelIDs.contains(channelID) else {
            return MonitorAdmissionEvent(channelID: channelID, admitted: false, reason: .unknownChannel)
        }
        if currentMonitorIDs.contains(channelID) {
            return MonitorAdmissionEvent(channelID: channelID, admitted: true)
        }
        let nextCount = currentMonitorIDs.count + 1
        if nextCount > capabilities.maxConcurrentAudioChannels {
            return MonitorAdmissionEvent(channelID: channelID, admitted: false, reason: .concurrentLimit)
        }
        if !capabilities.mixedMultiStream && !currentMonitorIDs.isEmpty {
            return MonitorAdmissionEvent(channelID: channelID, admitted: false, reason: .singleStreamOnly)
        }
        return MonitorAdmissionEvent(channelID: channelID, admitted: true)
    }

    /// Overlap: priority tier first, then earliest activity, then scan order index.
    public static func resolveOverlappingSpeakers(
        activities: [MonitorSpeakerActivity],
        priorityChannelIDs: Set<String>,
        scanOrder: [String]
    ) -> String? {
        guard !activities.isEmpty else { return nil }
        let orderIndex = Dictionary(uniqueKeysWithValues: scanOrder.enumerated().map { ($1, $0) })
        let priorityActs = activities.filter { priorityChannelIDs.contains($0.channelID) }
        let pool = priorityActs.isEmpty ? activities : priorityActs
        return pool.sorted { lhs, rhs in
            let li = orderIndex[lhs.channelID] ?? Int.max
            let ri = orderIndex[rhs.channelID] ?? Int.max
            if li != ri { return li < ri }
            return lhs.startedAtMonotonic < rhs.startedAtMonotonic
        }.first?.channelID
    }

    public static func effectiveAudioLayout(
        mode: ArcMonitorMode,
        capabilities: ArcHubMonitorCapabilities,
        monitorIDs: Set<String>,
        activeSpeakers: [MonitorSpeakerActivity],
        priorityChannelIDs: Set<String>,
        scanOrder: [String]
    ) -> MonitorAudioLayout {
        if case .visualOnly = mode { return .silent }
        guard capabilities.multiMonitor, !monitorIDs.isEmpty else { return .silent }

        let admitted = admittedAudioChannelIDs(monitorIDs: monitorIDs, capabilities: capabilities)
        let active = activeSpeakers.filter { admitted.contains($0.channelID) }

        if capabilities.splitStereo, admitted.count == 2 {
            let pair = admitted.sorted()
            return .stereo(left: pair[0], right: pair[1])
        }

        if capabilities.mixedMultiStream {
            let audible = active.isEmpty ? Array(admitted).sorted() : active.map(\.channelID).sorted()
            return audible.isEmpty ? .silent : .mixed(audible)
        }

        if let winner = resolveOverlappingSpeakers(
            activities: active,
            priorityChannelIDs: priorityChannelIDs,
            scanOrder: scanOrder
        ) {
            return .single(winner)
        }
        if let fallback = admitted.sorted().first {
            return .single(fallback)
        }
        return .silent
    }

    public static func priorityScanFocusChannel(
        plan: ScanPlan,
        priorityChannelIDs: Set<String>,
        activeSpeakers: [MonitorSpeakerActivity],
        scanIndex: Int,
        nowMonotonic: TimeInterval,
        lastAdvanceMonotonic: TimeInterval,
        hangUntilMonotonic: TimeInterval?
    ) -> (index: Int, focus: String?, hangUntil: TimeInterval?) {
        let activeIDs = Set(activeSpeakers.map(\.channelID))
        let priorityHit = plan.channelOrder.filter { priorityChannelIDs.contains($0) && activeIDs.contains($0) }
        if let focus = priorityHit.first {
            return (scanIndex, focus, nowMonotonic + plan.hangSeconds)
        }
        if let hangUntilMonotonic, nowMonotonic < hangUntilMonotonic, let focus = plan.channelOrder[safe: scanIndex] {
            return (scanIndex, focus, hangUntilMonotonic)
        }
        let activesInPlan = plan.channelOrder.filter { activeIDs.contains($0) }
        if let focus = activesInPlan.first, let idx = plan.channelOrder.firstIndex(of: focus) {
            return (idx, focus, nowMonotonic + plan.hangSeconds)
        }
        guard !plan.channelOrder.isEmpty else { return (0, nil, nil) }
        var idx = scanIndex % plan.channelOrder.count
        if nowMonotonic - lastAdvanceMonotonic >= plan.dwellSeconds {
            idx = (idx + 1) % plan.channelOrder.count
            return (idx, plan.channelOrder[idx], nil)
        }
        return (idx, plan.channelOrder[idx], hangUntilMonotonic)
    }
}

private extension Array {
    subscript(safe index: Int) -> Element? {
        guard indices.contains(index) else { return nil }
        return self[index]
    }
}