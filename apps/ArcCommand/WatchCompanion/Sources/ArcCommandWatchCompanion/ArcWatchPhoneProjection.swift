import ArcCommandSDK
import Foundation

/// iPhone-side projection from SDK stores into a Watch snapshot (#539).
@MainActor
public enum ArcWatchPhoneProjection {
  public static func project(
    sessionSnapshot: ArcSessionSnapshot,
    directory: ArcDirectoryStore,
    monitorController: ArcMonitorController?,
    historyStore: ArcTransmissionHistoryStore?,
    profileID: String?,
    iphoneLink: ArcWatchIPhoneLinkFlag = .connected,
    sessionCleared: Bool = false,
    now: Date
  ) -> ArcWatchSnapshot {
    let labels = directory.channels.mapValues(\.label)
    let transmitID = directory.transmitChannelID
    let transmitLabel = transmitID.flatMap { id in labels[id] ?? directory.channels[id]?.label }

    let history = historyStore?.orderedRecords() ?? []

    let inputs = ArcWatchSnapshotBuilder.PhoneInputs(
      snapshot: sessionSnapshot,
      profileID: profileID,
      transmitChannelID: transmitID,
      transmitChannelLabel: transmitLabel,
      channelLabels: labels,
      monitorTelemetry: monitorController?.lastTelemetry,
      historyRecords: history,
      iphoneLink: iphoneLink,
      sessionCleared: sessionCleared
    )
    return ArcWatchSnapshotBuilder.build(from: inputs, now: now)
  }

  public static func projectLogoutClear(now: Date) -> ArcWatchSnapshot {
    ArcWatchSnapshotBuilder.clearedSnapshot(emittedAt: now)
  }
}