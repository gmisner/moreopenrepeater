import ArcCommandSDK
import Foundation

public enum ArcWatchSnapshotBuilder {
  public static func clearedSnapshot(emittedAt: Date) -> ArcWatchSnapshot {
    ArcWatchSnapshot(
      snapshotEmittedAt: emittedAt,
      connectionPhaseSummary: "cleared",
      iphoneLink: .disconnected,
      sessionCleared: true,
      freshnessPolicy: ArcWatchFreshnessPolicyPayload(staleAfterSeconds: 5, offlineAfterSeconds: 15),
      channels: [],
      historyTail: []
    )
  }

  public static func connectionPhaseSummary(_ phase: ArcConnectionPhase) -> String {
    switch phase {
    case .disconnected: return "disconnected"
    case .discovering: return "discovering"
    case .authenticating: return "authenticating"
    case .connectingSignaling: return "connecting"
    case .awaitingWelcome: return "awaiting_welcome"
    case .active: return "active"
    case .unsupportedProtocol: return "unsupported_protocol"
    case .failed: return "failed"
    }
  }

  public static func pttPhaseLabel(_ phase: ArcPTTPresentationPhase) -> String {
    switch phase {
    case .idle: return "idle"
    case .requesting: return "requesting"
    case .granted: return "granted"
    case .denied: return "denied"
    }
  }

  public struct PhoneInputs: Sendable {
    public var snapshot: ArcSessionSnapshot
    public var profileID: String?
    public var transmitChannelID: String?
    public var transmitChannelLabel: String?
    public var channelLabels: [String: String]
    public var monitorTelemetry: MonitorScanTelemetry?
    public var historyRecords: [ArcTransmissionHistoryRecord]
    public var activeSpeakerChannelID: String?
    public var activeSpeakerRef: String?
    public var activeSpeakerDisplay: String?
    public var iphoneLink: ArcWatchIPhoneLinkFlag
    public var sessionCleared: Bool
    public var historyTailLimit: Int

    public init(
      snapshot: ArcSessionSnapshot,
      profileID: String? = nil,
      transmitChannelID: String? = nil,
      transmitChannelLabel: String? = nil,
      channelLabels: [String: String] = [:],
      monitorTelemetry: MonitorScanTelemetry? = nil,
      historyRecords: [ArcTransmissionHistoryRecord] = [],
      activeSpeakerChannelID: String? = nil,
      activeSpeakerRef: String? = nil,
      activeSpeakerDisplay: String? = nil,
      iphoneLink: ArcWatchIPhoneLinkFlag = .connected,
      sessionCleared: Bool = false,
      historyTailLimit: Int = ArcWatchSnapshotConstants.defaultHistoryTailCount
    ) {
      self.snapshot = snapshot
      self.profileID = profileID
      self.transmitChannelID = transmitChannelID
      self.transmitChannelLabel = transmitChannelLabel
      self.channelLabels = channelLabels
      self.monitorTelemetry = monitorTelemetry
      self.historyRecords = historyRecords
      self.activeSpeakerChannelID = activeSpeakerChannelID
      self.activeSpeakerRef = activeSpeakerRef
      self.activeSpeakerDisplay = activeSpeakerDisplay
      self.iphoneLink = iphoneLink
      self.sessionCleared = sessionCleared
      self.historyTailLimit = historyTailLimit
    }
  }

  public static func build(from inputs: PhoneInputs, now: Date) -> ArcWatchSnapshot {
    if inputs.sessionCleared {
      return clearedSnapshot(emittedAt: now)
    }

    let policy = inputs.snapshot.welcome?.freshnessPolicy ?? ChannelFreshnessPolicy()
    let freshness = ArcWatchFreshnessPolicyPayload(
      staleAfterSeconds: policy.staleAfterSeconds,
      offlineAfterSeconds: policy.offlineAfterSeconds
    )

    let hubDisconnected = inputs.snapshot.phase != .active
    let iphoneLink: ArcWatchIPhoneLinkFlag = inputs.iphoneLink == .disconnected ? .disconnected : .connected

    var channelRows: [ArcWatchChannelRow] = []
    for (channelID, state) in inputs.snapshot.channelStates.sorted(by: { $0.key < $1.key }) {
      let label = inputs.channelLabels[channelID] ?? channelID
      channelRows.append(
        ArcWatchChannelRow(
          channelID: channelID,
          label: label,
          state: state.rawValue
        )
      )
    }

    let monitorPayload = inputs.monitorTelemetry.map { telemetry in
      ArcWatchMonitorTelemetryPayload(
        modeLabel: telemetry.modeLabel,
        focusChannelID: telemetry.focusChannelID,
        admittedMonitorCount: telemetry.admittedMonitorCount,
        lastRefusalCode: telemetry.lastRefusal?.reason?.rawValue
      )
    }

    let tail = buildHistoryTail(inputs.historyRecords, limit: inputs.historyTailLimit)

    var speaker: ArcWatchActiveSpeakerPayload?
    if let channelID = inputs.activeSpeakerChannelID, let ref = inputs.activeSpeakerRef {
      speaker = ArcWatchActiveSpeakerPayload(
        channelID: channelID,
        speakerRef: ref,
        displayLabel: inputs.activeSpeakerDisplay
      )
    }

    let linkForSummary = hubDisconnected || iphoneLink == .disconnected ? ArcWatchIPhoneLinkFlag.disconnected : .connected

    return ArcWatchSnapshot(
      snapshotEmittedAt: now,
      profileID: inputs.profileID,
      hubID: inputs.snapshot.selectedHubID ?? inputs.snapshot.welcome?.hubID,
      connectionPhaseSummary: connectionPhaseSummary(inputs.snapshot.phase),
      iphoneLink: linkForSummary,
      sessionCleared: false,
      freshnessPolicy: freshness,
      txDestinationChannelID: inputs.transmitChannelID,
      txDestinationLabel: inputs.transmitChannelLabel,
      monitorTelemetry: monitorPayload,
      channels: channelRows,
      activeSpeaker: speaker,
      pttPhaseLabel: pttPhaseLabel(inputs.snapshot.ptt),
      historyTail: tail
    )
  }

  private static func buildHistoryTail(
    _ records: [ArcTransmissionHistoryRecord],
    limit: Int
  ) -> [ArcWatchHistoryTailRow] {
    let bounded = records.sorted { $0.startedAt > $1.startedAt }.prefix(max(0, limit))
    return bounded.map { row in
      ArcWatchHistoryTailRow(
        id: row.id,
        direction: row.direction.rawValue,
        channelID: row.channelID,
        channelLabel: row.channelLabel,
        speakerRef: row.speakerRef,
        startedAt: row.startedAt,
        txState: row.txState?.rawValue
      )
    }
  }
}