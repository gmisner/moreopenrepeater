import Foundation
import Observation

/// Bounded in-memory RX/TX session metadata for live activity + history (#535).
@Observable
@MainActor
public final class ArcTransmissionHistoryStore {
    public private(set) var records: [ArcTransmissionHistoryRecord] = []
    public private(set) var droppedByRetention: Int = 0
    public private(set) var deduplicatedEvents: Int = 0
    public private(set) var evictedPendingTxRequests: Int = 0

    /// Unmatched `tx.request` entries retained for late `tx.decision` channel resolution.
    public var pendingTxRequestCount: Int { pendingTXByRequestMessageID.count }

    public var policy: ArcTransmissionHistoryPolicy

    private var seenEventIDs: Set<String> = []
    private var openRXByChannel: [String: ArcTransmissionHistoryRecord] = [:]
    private var openTXByGrantID: [String: ArcTransmissionHistoryRecord] = [:]
    private var pendingTXByChannel: [String: ArcTransmissionHistoryRecord] = [:]
    private var pendingTXByRequestMessageID: [String: ArcTransmissionHistoryRecord] = [:]

    public init(policy: ArcTransmissionHistoryPolicy = .labDefault) {
        self.policy = policy
    }

    public func resetRetentionCounters() {
        droppedByRetention = 0
        deduplicatedEvents = 0
        evictedPendingTxRequests = 0
    }

    public func filteredRecords(_ filter: ArcTransmissionHistoryFilter = ArcTransmissionHistoryFilter()) -> [ArcTransmissionHistoryRecord] {
        records.filter { matches($0, filter: filter) }
    }

    /// Deterministic ordering: newest `startedAt`, then higher `sequence`, then `eventMessageID`.
    public func orderedRecords(_ filter: ArcTransmissionHistoryFilter = ArcTransmissionHistoryFilter()) -> [ArcTransmissionHistoryRecord] {
        filteredRecords(filter).sorted(by: Self.sortPredicate)
    }

    public func clearAll() {
        records = []
        seenEventIDs = []
        openRXByChannel = [:]
        openTXByGrantID = [:]
        pendingTXByChannel = [:]
        pendingTXByRequestMessageID = [:]
    }

    @discardableResult
    public func ingestSitePresence(
        _ batch: SitePresenceBatch,
        channelResolver: (String) -> String?,
        channelLabel: (String) -> String?,
        now: Date
    ) -> Bool {
        guard registerEvent(header: batch.header) else { return false }
        var changed = false
        for row in batch.rows {
            let channelID = channelResolver(row.siteID)
            guard let channelID else { continue }
            if let speaker = row.activeSpeaker {
                changed = startRX(
                    channelID: channelID,
                    channelLabel: channelLabel(channelID),
                    speaker: speaker,
                    header: batch.header,
                    at: row.lastSeenAt
                ) || changed
            } else {
                changed = endRX(channelID: channelID, at: row.lastSeenAt) || changed
            }
        }
        prune(now: now)
        return changed
    }

    @discardableResult
    public func ingestTxRequest(_ request: TxRequest, channelLabel: String?, now: Date) -> Bool {
        guard registerEvent(header: request.header) else { return false }
        let record = ArcTransmissionHistoryRecord(
            id: stableRowID(header: request.header, suffix: "tx-req"),
            eventMessageID: request.header.messageID,
            sequence: request.header.seq,
            bootID: request.header.bootID,
            direction: .tx,
            channelID: request.channelID,
            channelLabel: channelLabel,
            startedAt: request.header.emittedAt,
            txState: .requested,
            correlationID: request.header.correlationID
        )
        pendingTXByChannel[request.channelID] = record
        pendingTXByRequestMessageID[request.header.messageID] = record
        upsertCompleted(record)
        prune(now: now)
        return true
    }

    @discardableResult
    public func ingestTxDecision(
        _ decision: TxDecision,
        channelLabel: (String) -> String?,
        now: Date
    ) -> Bool {
        guard registerEvent(header: decision.header) else { return false }
        let resolved = resolveTxDecisionChannel(decision, channelLabel: channelLabel)
        let resolvedChannel = resolved.channelID
        let label = resolved.label
        switch decision.status {
        case .granted:
            guard let grantID = decision.grantID, decision.txLeaseExpiresAt != nil else {
                upsertCompleted(
                    ArcTransmissionHistoryRecord(
                        id: stableRowID(header: decision.header, suffix: "tx-grant-incomplete"),
                        eventMessageID: decision.header.messageID,
                        sequence: decision.header.seq,
                        bootID: decision.header.bootID,
                        direction: .tx,
                        channelID: resolvedChannel,
                        channelLabel: label,
                        startedAt: decision.header.emittedAt,
                        txState: .denied,
                        denialCode: "tx.grant_incomplete",
                        correlationID: decision.header.correlationID
                    )
                )
                prune(now: now)
                return true
            }
            let open = ArcTransmissionHistoryRecord(
                id: stableRowID(header: decision.header, suffix: "tx-\(grantID)"),
                eventMessageID: decision.header.messageID,
                sequence: decision.header.seq,
                bootID: decision.header.bootID,
                direction: .tx,
                channelID: resolvedChannel,
                channelLabel: label,
                startedAt: decision.header.emittedAt,
                txState: .confirmed,
                correlationID: decision.header.correlationID
            )
            openTXByGrantID[grantID] = open
            upsertCompleted(open)
        case .denied, .expired, .revoked:
            let state: ArcTxLifecycleState = {
                switch decision.status {
                case .denied: .denied
                case .expired: .expired
                case .revoked: .revoked
                default: .denied
                }
            }()
            upsertCompleted(
                ArcTransmissionHistoryRecord(
                    id: stableRowID(header: decision.header, suffix: "tx-\(state.rawValue)"),
                    eventMessageID: decision.header.messageID,
                    sequence: decision.header.seq,
                    bootID: decision.header.bootID,
                    direction: .tx,
                    channelID: resolvedChannel,
                    channelLabel: label,
                    startedAt: decision.header.emittedAt,
                    endedAt: decision.header.emittedAt,
                    txState: state,
                    denialCode: decision.error?.code,
                    correlationID: decision.header.correlationID
                )
            )
        case .duplicate:
            upsertCompleted(
                ArcTransmissionHistoryRecord(
                    id: stableRowID(header: decision.header, suffix: "tx-dup"),
                    eventMessageID: decision.header.messageID,
                    sequence: decision.header.seq,
                    bootID: decision.header.bootID,
                    direction: .tx,
                    channelID: resolvedChannel,
                    channelLabel: label,
                    startedAt: decision.header.emittedAt,
                    endedAt: decision.header.emittedAt,
                    txState: .duplicate,
                    denialCode: decision.error?.code,
                    correlationID: decision.header.correlationID
                )
            )
        case .released:
            if let grantID = decision.grantID, var open = openTXByGrantID.removeValue(forKey: grantID) {
                open.endedAt = decision.header.emittedAt
                open.txState = .released
                upsertCompleted(open)
            } else {
                upsertCompleted(
                    ArcTransmissionHistoryRecord(
                        id: stableRowID(header: decision.header, suffix: "tx-released"),
                        eventMessageID: decision.header.messageID,
                        sequence: decision.header.seq,
                        bootID: decision.header.bootID,
                        direction: .tx,
                        channelID: resolvedChannel,
                        channelLabel: label,
                        startedAt: decision.header.emittedAt,
                        endedAt: decision.header.emittedAt,
                        txState: .released,
                        correlationID: decision.header.correlationID
                    )
                )
            }
        }
        prune(now: now)
        return true
    }

    /// Lab helper: maps simple RX/confirmed-TX activity ticks into session rows (replaces fixture-only timeline inserts).
    @discardableResult
    public func ingestLabActivity(
        channelID: String,
        channelLabel: String?,
        activity: ArcLabRadioActivity,
        speaker: SpeakerIdentity? = nil,
        now: Date
    ) -> Bool {
        let header = MessageHeader(
            schemaVersion: ArcCommandConstants.schemaVersion,
            messageID: ArcTransmissionHistoryStore.labMessageID(channelID: channelID, activity: activity, now: now),
            emittedAt: now,
            bootID: "lab",
            seq: Int(now.timeIntervalSinceReferenceDate),
            source: MessageSource(module: "arc-cmd-lab", version: "0.0.0"),
            correlationID: nil,
            requestID: nil
        )
        guard registerEvent(header: header) else { return false }
        switch activity {
        case .idle:
            _ = endRX(channelID: channelID, at: now)
        case .receiving:
            if let speaker {
                _ = startRX(
                    channelID: channelID,
                    channelLabel: channelLabel,
                    speaker: speaker,
                    header: header,
                    at: now
                )
            } else {
                _ = startRX(
                    channelID: channelID,
                    channelLabel: channelLabel,
                    speaker: nil,
                    header: header,
                    at: now
                )
            }
        case .transmittingConfirmed:
            let grantID = "lab-\(channelID)"
            let open = ArcTransmissionHistoryRecord(
                id: stableRowID(header: header, suffix: "lab-tx"),
                eventMessageID: header.messageID,
                sequence: header.seq,
                bootID: header.bootID,
                direction: .tx,
                channelID: channelID,
                channelLabel: channelLabel,
                startedAt: now,
                txState: .confirmed,
                correlationID: header.correlationID
            )
            openTXByGrantID[grantID] = open
            upsertCompleted(open)
        }
        prune(now: now)
        return true
    }

    // MARK: - Private

    private func resolveTxDecisionChannel(
        _ decision: TxDecision,
        channelLabel: (String) -> String?
    ) -> (channelID: String, label: String?) {
        if let requestID = decision.header.requestID,
           let pending = pendingTXByRequestMessageID[requestID]
        {
            removePendingTxRequest(messageID: requestID, record: pending, evicted: false)
            let label = pending.channelLabel ?? channelLabel(pending.channelID)
            return (pending.channelID, label)
        }
        return ("unknown", nil)
    }

    private func registerEvent(header: MessageHeader) -> Bool {
        if seenEventIDs.contains(header.messageID) {
            deduplicatedEvents += 1
            return false
        }
        seenEventIDs.insert(header.messageID)
        if seenEventIDs.count > policy.maxRecordCount * 4 {
            seenEventIDs = Set(records.suffix(policy.maxRecordCount).map(\.eventMessageID))
        }
        return true
    }

  @discardableResult
    private func startRX(
        channelID: String,
        channelLabel: String?,
        speaker: SpeakerIdentity?,
        header: MessageHeader,
        at: Date
    ) -> Bool {
        if openRXByChannel[channelID] != nil {
            _ = endRX(channelID: channelID, at: at)
        }
        var record = ArcTransmissionHistoryRecord(
            id: stableRowID(header: header, suffix: "rx-\(channelID)"),
            eventMessageID: header.messageID,
            sequence: header.seq,
            bootID: header.bootID,
            direction: .rx,
            channelID: channelID,
            channelLabel: channelLabel,
            speakerRef: speaker?.speakerRef,
            callsign: speaker?.callsign,
            displayName: speaker?.displayName,
            startedAt: at,
            correlationID: header.correlationID
        )
        if record.speakerRef == nil, record.callsign == nil, record.displayName == nil {
            record.speakerRef = "speaker:unknown"
        }
        openRXByChannel[channelID] = record
        upsertCompleted(record)
        return true
    }

    @discardableResult
    private func endRX(channelID: String, at: Date) -> Bool {
        guard var open = openRXByChannel.removeValue(forKey: channelID) else { return false }
        open.endedAt = at
        upsertCompleted(open)
        return true
    }

    private func upsertCompleted(_ record: ArcTransmissionHistoryRecord) {
        if let index = records.firstIndex(where: { $0.id == record.id }) {
            records[index] = record
        } else {
            records.append(record)
        }
        records.sort(by: Self.sortPredicate)
    }

    private func prune(now: Date) {
        prunePendingTxRequests(now: now)

        let cutoff = now.addingTimeInterval(-policy.maxAgeSeconds)
        let beforeCount = records.count
        records = records.filter { $0.startedAt >= cutoff }
        droppedByRetention += beforeCount - records.count

        while records.count > policy.maxRecordCount {
            records.removeLast()
            droppedByRetention += 1
        }
    }

    private func prunePendingTxRequests(now: Date) {
        let ageCutoff = now.addingTimeInterval(-policy.maxPendingTxRequestAgeSeconds)
        let expiredIDs = pendingTXByRequestMessageID.compactMap { messageID, record in
            record.startedAt < ageCutoff ? messageID : nil
        }
        for messageID in expiredIDs {
            guard let record = pendingTXByRequestMessageID[messageID] else { continue }
            removePendingTxRequest(messageID: messageID, record: record, evicted: true)
        }

        while pendingTXByRequestMessageID.count > policy.maxPendingTxRequestCount {
            guard let oldest = pendingTXByRequestMessageID.min(by: Self.pendingTxEvictionOrder) else { break }
            removePendingTxRequest(messageID: oldest.key, record: oldest.value, evicted: true)
        }
    }

    private func removePendingTxRequest(messageID: String, record: ArcTransmissionHistoryRecord, evicted: Bool) {
        pendingTXByRequestMessageID.removeValue(forKey: messageID)
        if pendingTXByChannel[record.channelID]?.id == record.id {
            pendingTXByChannel.removeValue(forKey: record.channelID)
        }
        if evicted {
            evictedPendingTxRequests += 1
        }
    }

    private static func pendingTxEvictionOrder(
        _ lhs: (key: String, value: ArcTransmissionHistoryRecord),
        _ rhs: (key: String, value: ArcTransmissionHistoryRecord)
    ) -> Bool {
        if lhs.value.startedAt != rhs.value.startedAt { return lhs.value.startedAt < rhs.value.startedAt }
        return lhs.key < rhs.key
    }

    private func matches(_ record: ArcTransmissionHistoryRecord, filter: ArcTransmissionHistoryFilter) -> Bool {
        if let channelIDs = filter.channelIDs, !channelIDs.contains(record.channelID) { return false }
        if let directions = filter.directions, !directions.contains(record.direction) { return false }
        if let speaker = filter.speakerRef, record.speakerRef != speaker { return false }
        if let after = filter.startedAfter, record.startedAt < after { return false }
        if let before = filter.startedBefore, record.startedAt > before { return false }
        return true
    }

    private static func sortPredicate(_ lhs: ArcTransmissionHistoryRecord, _ rhs: ArcTransmissionHistoryRecord) -> Bool {
        if lhs.startedAt != rhs.startedAt { return lhs.startedAt > rhs.startedAt }
        if lhs.sequence != rhs.sequence { return lhs.sequence > rhs.sequence }
        return lhs.eventMessageID > rhs.eventMessageID
    }

    private func stableRowID(header: MessageHeader, suffix: String) -> String {
        "\(header.bootID)-\(header.seq)-\(suffix)"
    }

    private static func labMessageID(channelID: String, activity: ArcLabRadioActivity, now: Date) -> String {
        let tick = Int(now.timeIntervalSinceReferenceDate * 1000)
        return "lab\(tick)\(channelID.hashValue & 0xffff)\(activity.rawValue.prefix(2))"
    }
}

/// Lab activity surface for ingest without design-system dependency.
public enum ArcLabRadioActivity: String, Sendable {
    case idle
    case receiving
    case transmittingConfirmed
}