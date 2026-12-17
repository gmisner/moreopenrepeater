import Foundation

public enum ArcWatchSnapshotCodecError: Error, Equatable, Sendable {
    case invalidRoot
    case unsupportedSchema(String)
    case unsupportedVersion(Int)
    case missingField(String)
    case invalidDate(String)
}

/// Property-list–friendly WatchConnectivity application context (#539).
public enum ArcWatchSnapshotCodec {
    private enum Key {
        static let schema = "schema"
        static let version = "version"
        static let snapshotEmittedAt = "snapshot_emitted_at"
        static let profileID = "profile_id"
        static let hubID = "hub_id"
        static let connectionPhase = "connection_phase"
        static let iphoneLink = "iphone_link"
        static let sessionCleared = "session_cleared"
        static let freshnessPolicy = "freshness_policy"
        static let staleAfterS = "stale_after_s"
        static let offlineAfterS = "offline_after_s"
        static let txDestinationChannelID = "tx_destination_channel_id"
        static let txDestinationLabel = "tx_destination_label"
        static let monitorTelemetry = "monitor_telemetry"
        static let modeLabel = "mode_label"
        static let focusChannelID = "focus_channel_id"
        static let admittedMonitorCount = "admitted_monitor_count"
        static let lastRefusalCode = "last_refusal_code"
        static let channels = "channels"
        static let channelID = "id"
        static let label = "label"
        static let state = "state"
        static let lastSeenAgeS = "last_seen_age_s"
        static let activeSpeaker = "active_speaker"
        static let speakerRef = "speaker_ref"
        static let displayLabel = "display_label"
        static let pttPhase = "ptt_phase"
        static let historyTail = "history_tail"
        static let direction = "direction"
        static let startedAt = "started_at"
        static let txState = "tx_state"
    }

    public static func applicationContext(from snapshot: ArcWatchSnapshot) -> [String: Any] {
        var root: [String: Any] = [
            Key.schema: snapshot.schema,
            Key.version: snapshot.version,
            Key.snapshotEmittedAt: isoString(snapshot.snapshotEmittedAt),
            Key.connectionPhase: snapshot.connectionPhaseSummary,
            Key.iphoneLink: snapshot.iphoneLink.rawValue,
            Key.sessionCleared: snapshot.sessionCleared,
            Key.freshnessPolicy: [
                Key.staleAfterS: snapshot.freshnessPolicy.staleAfterSeconds,
                Key.offlineAfterS: snapshot.freshnessPolicy.offlineAfterSeconds,
            ],
            Key.pttPhase: snapshot.pttPhaseLabel,
            Key.channels: snapshot.channels.map(channelDict),
            Key.historyTail: snapshot.historyTail.map(historyDict),
        ]
        if let profileID = snapshot.profileID { root[Key.profileID] = profileID }
        if let hubID = snapshot.hubID { root[Key.hubID] = hubID }
        if let txID = snapshot.txDestinationChannelID { root[Key.txDestinationChannelID] = txID }
        if let txLabel = snapshot.txDestinationLabel { root[Key.txDestinationLabel] = txLabel }
        if let monitor = snapshot.monitorTelemetry {
            root[Key.monitorTelemetry] = monitorDict(monitor)
        }
        if let speaker = snapshot.activeSpeaker {
            root[Key.activeSpeaker] = speakerDict(speaker)
        }
        return ArcWatchRedaction.scrubApplicationContext(root)
    }

    public static func decode(_ context: [String: Any]) throws -> ArcWatchSnapshot {
        let scrubbed = ArcWatchRedaction.scrubApplicationContext(context)
        guard let schema = scrubbed[Key.schema] as? String else { throw ArcWatchSnapshotCodecError.missingField(Key.schema) }
        guard schema == ArcWatchSnapshotConstants.schema else {
            throw ArcWatchSnapshotCodecError.unsupportedSchema(schema)
        }
        guard let version = scrubbed[Key.version] as? Int else { throw ArcWatchSnapshotCodecError.missingField(Key.version) }
        guard version == ArcWatchSnapshotConstants.schemaVersion else {
            throw ArcWatchSnapshotCodecError.unsupportedVersion(version)
        }
        guard let emittedRaw = scrubbed[Key.snapshotEmittedAt] as? String else {
            throw ArcWatchSnapshotCodecError.missingField(Key.snapshotEmittedAt)
        }
        guard let emittedAt = parseDate(emittedRaw) else {
            throw ArcWatchSnapshotCodecError.invalidDate(emittedRaw)
        }
        let phase = scrubbed[Key.connectionPhase] as? String ?? "unknown"
        let linkRaw = scrubbed[Key.iphoneLink] as? String ?? ArcWatchIPhoneLinkFlag.connected.rawValue
        let link = ArcWatchIPhoneLinkFlag(rawValue: linkRaw) ?? .connected
        let cleared = scrubbed[Key.sessionCleared] as? Bool ?? false
        let policy = try decodePolicy(scrubbed[Key.freshnessPolicy])

        return ArcWatchSnapshot(
            snapshotEmittedAt: emittedAt,
            profileID: scrubbed[Key.profileID] as? String,
            hubID: scrubbed[Key.hubID] as? String,
            connectionPhaseSummary: phase,
            iphoneLink: link,
            sessionCleared: cleared,
            freshnessPolicy: policy,
            txDestinationChannelID: scrubbed[Key.txDestinationChannelID] as? String,
            txDestinationLabel: scrubbed[Key.txDestinationLabel] as? String,
            monitorTelemetry: decodeMonitor(scrubbed[Key.monitorTelemetry]),
            channels: decodeChannels(scrubbed[Key.channels]),
            activeSpeaker: decodeSpeaker(scrubbed[Key.activeSpeaker]),
            pttPhaseLabel: scrubbed[Key.pttPhase] as? String ?? "idle",
            historyTail: decodeHistory(scrubbed[Key.historyTail])
        )
    }

    public static func clearedContext(emittedAt: Date) -> [String: Any] {
        applicationContext(from: ArcWatchSnapshotBuilder.clearedSnapshot(emittedAt: emittedAt))
    }

    // MARK: - Private

    private static func isoString(_ date: Date) -> String {
        let fractional = ISO8601DateFormatter()
        fractional.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return fractional.string(from: date)
    }

    private static func parseDate(_ raw: String) -> Date? {
        let fractional = ISO8601DateFormatter()
        fractional.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        if let d = fractional.date(from: raw) { return d }
        let whole = ISO8601DateFormatter()
        whole.formatOptions = [.withInternetDateTime]
        return whole.date(from: raw)
    }

    private static func decodePolicy(_ value: Any?) throws -> ArcWatchFreshnessPolicyPayload {
        guard let dict = value as? [String: Any] else {
            return ArcWatchFreshnessPolicyPayload(staleAfterSeconds: 5, offlineAfterSeconds: 15)
        }
        let stale = (dict[Key.staleAfterS] as? NSNumber)?.doubleValue ?? 5
        let offline = (dict[Key.offlineAfterS] as? NSNumber)?.doubleValue ?? 15
        return ArcWatchFreshnessPolicyPayload(staleAfterSeconds: stale, offlineAfterSeconds: offline)
    }

    private static func channelDict(_ row: ArcWatchChannelRow) -> [String: Any] {
        var d: [String: Any] = [
            Key.channelID: row.channelID,
            Key.label: row.label,
            Key.state: row.state,
        ]
        if let age = row.lastSeenAgeSeconds {
            d[Key.lastSeenAgeS] = age
        }
        return d
    }

    private static func monitorDict(_ monitor: ArcWatchMonitorTelemetryPayload) -> [String: Any] {
        var d: [String: Any] = [
            Key.modeLabel: monitor.modeLabel,
            Key.admittedMonitorCount: monitor.admittedMonitorCount,
        ]
        if let focus = monitor.focusChannelID { d[Key.focusChannelID] = focus }
        if let refusal = monitor.lastRefusalCode { d[Key.lastRefusalCode] = refusal }
        return d
    }

    private static func speakerDict(_ speaker: ArcWatchActiveSpeakerPayload) -> [String: Any] {
        var d: [String: Any] = [
            Key.channelID: speaker.channelID,
            Key.speakerRef: speaker.speakerRef,
        ]
        if let label = speaker.displayLabel { d[Key.displayLabel] = label }
        return d
    }

    private static func historyDict(_ row: ArcWatchHistoryTailRow) -> [String: Any] {
        var d: [String: Any] = [
            Key.channelID: row.channelID,
            Key.direction: row.direction,
            Key.startedAt: isoString(row.startedAt),
            "history_id": row.id,
        ]
        if let label = row.channelLabel { d[Key.label] = label }
        if let ref = row.speakerRef { d[Key.speakerRef] = ref }
        if let tx = row.txState { d[Key.txState] = tx }
        return d
    }

    private static func decodeMonitor(_ value: Any?) -> ArcWatchMonitorTelemetryPayload? {
        guard let dict = value as? [String: Any] else { return nil }
        let mode = dict[Key.modeLabel] as? String ?? "idle"
        let count = dict[Key.admittedMonitorCount] as? Int ?? 0
        return ArcWatchMonitorTelemetryPayload(
            modeLabel: mode,
            focusChannelID: dict[Key.focusChannelID] as? String,
            admittedMonitorCount: count,
            lastRefusalCode: dict[Key.lastRefusalCode] as? String
        )
    }

    private static func decodeChannels(_ value: Any?) -> [ArcWatchChannelRow] {
        guard let array = value as? [[String: Any]] else { return [] }
        return array.compactMap { dict in
            guard let id = dict[Key.channelID] as? String else { return nil }
            let label = dict[Key.label] as? String ?? id
            let state = dict[Key.state] as? String ?? "unknown"
            let age = (dict[Key.lastSeenAgeS] as? NSNumber)?.doubleValue
            return ArcWatchChannelRow(channelID: id, label: label, state: state, lastSeenAgeSeconds: age)
        }
    }

    private static func decodeSpeaker(_ value: Any?) -> ArcWatchActiveSpeakerPayload? {
        guard let dict = value as? [String: Any],
              let channelID = dict[Key.channelID] as? String,
              let ref = dict[Key.speakerRef] as? String else { return nil }
        return ArcWatchActiveSpeakerPayload(
            channelID: channelID,
            speakerRef: ref,
            displayLabel: dict[Key.displayLabel] as? String
        )
    }

    private static func decodeHistory(_ value: Any?) -> [ArcWatchHistoryTailRow] {
        guard let array = value as? [[String: Any]] else { return [] }
        return array.compactMap { dict in
            guard let id = dict["history_id"] as? String ?? dict[Key.channelID] as? String,
                  let channelID = dict[Key.channelID] as? String,
                  let direction = dict[Key.direction] as? String,
                  let startedRaw = dict[Key.startedAt] as? String,
                  let startedAt = parseDate(startedRaw) else { return nil }
            return ArcWatchHistoryTailRow(
                id: id,
                direction: direction,
                channelID: channelID,
                channelLabel: dict[Key.label] as? String,
                speakerRef: dict[Key.speakerRef] as? String,
                startedAt: startedAt,
                txState: dict[Key.txState] as? String
            )
        }
    }
}