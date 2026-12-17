import Foundation

public enum ArcWatchHubLinkPresentation: Equatable, Sendable {
  case cleared
  case hubOffline
  case hubActive
}

public enum ArcWatchPhoneSyncPresentation: Equatable, Sendable {
  case awaitingFirstContext
  case live(snapshotAge: TimeInterval)
  case iphoneDisconnected(lastSnapshotAge: TimeInterval)
  case staleSync(sinceLastContext: TimeInterval)
}

public struct ArcWatchCompanionPresentation: Equatable, Sendable {
  public var hubLink: ArcWatchHubLinkPresentation
  public var phoneSync: ArcWatchPhoneSyncPresentation
  public var snapshot: ArcWatchSnapshot?
  public var complicationPrimaryLabel: String?
  public var complicationSecondaryLabel: String?
  public var showsSensitiveFields: Bool

  public init(
    hubLink: ArcWatchHubLinkPresentation,
    phoneSync: ArcWatchPhoneSyncPresentation,
    snapshot: ArcWatchSnapshot?,
    complicationPrimaryLabel: String? = nil,
    complicationSecondaryLabel: String? = nil,
    showsSensitiveFields: Bool = true
  ) {
    self.hubLink = hubLink
    self.phoneSync = phoneSync
    self.snapshot = snapshot
    self.complicationPrimaryLabel = complicationPrimaryLabel
    self.complicationSecondaryLabel = complicationSecondaryLabel
    self.showsSensitiveFields = showsSensitiveFields
  }
}

public enum ArcWatchPresentationEngine {
  public static func derive(
    snapshot: ArcWatchSnapshot?,
    lastContextReceivedAt: Date?,
    now: Date,
    preferences: ArcWatchCompanionPreferences = .labDefault
  ) -> ArcWatchCompanionPresentation {
    guard let snapshot, !snapshot.sessionCleared else {
      return ArcWatchCompanionPresentation(
        hubLink: .cleared,
        phoneSync: .awaitingFirstContext,
        snapshot: nil,
        showsSensitiveFields: false
      )
    }

    let snapshotAge = now.timeIntervalSince(snapshot.snapshotEmittedAt)
    let hubLink: ArcWatchHubLinkPresentation = snapshot.connectionPhaseSummary == "active"
      ? .hubActive : .hubOffline

    let phoneSync: ArcWatchPhoneSyncPresentation
    if snapshot.iphoneLink == .disconnected {
      phoneSync = .iphoneDisconnected(lastSnapshotAge: snapshotAge)
    } else if let receivedAt = lastContextReceivedAt {
      let sinceContext = now.timeIntervalSince(receivedAt)
      if sinceContext >= preferences.staleSyncThresholdSeconds {
        phoneSync = .staleSync(sinceLastContext: sinceContext)
      } else {
        phoneSync = .live(snapshotAge: snapshotAge)
      }
    } else {
      phoneSync = .awaitingFirstContext
    }

    let (primary, secondary) = complicationLabels(snapshot: snapshot, preferences: preferences)

    return ArcWatchCompanionPresentation(
      hubLink: hubLink,
      phoneSync: phoneSync,
      snapshot: snapshot,
      complicationPrimaryLabel: primary,
      complicationSecondaryLabel: secondary,
      showsSensitiveFields: true
    )
  }

  private static func complicationLabels(
    snapshot: ArcWatchSnapshot,
    preferences: ArcWatchCompanionPreferences
  ) -> (String?, String?) {
    switch preferences.complicationLine {
    case .txDestination:
      let label = snapshot.txDestinationLabel ?? snapshot.txDestinationChannelID ?? "—"
      return (label, snapshot.connectionPhaseSummary)
    case .monitorFocus:
      let focus = snapshot.monitorTelemetry?.focusChannelID ?? "—"
      let mode = snapshot.monitorTelemetry?.modeLabel ?? "idle"
      return (focus, mode)
    }
  }
}