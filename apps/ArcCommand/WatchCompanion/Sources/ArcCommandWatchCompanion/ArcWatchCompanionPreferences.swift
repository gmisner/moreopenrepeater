import Foundation

public enum ArcWatchComplicationLine: String, Sendable, Codable, CaseIterable {
  case txDestination
  case monitorFocus
}

public enum ArcWatchHapticEvent: String, Sendable, Codable, CaseIterable {
  case hubSessionLost = "hub_session_lost"
  case channelStale = "channel_stale"
  case channelOffline = "channel_offline"
  case speakerStarted = "speaker_started"
  case txGrantMirror = "tx_grant_mirror"
  case txDenyMirror = "tx_deny_mirror"
}

/// Lab / operator-tunable notification and complication preferences (#539).
public struct ArcWatchCompanionPreferences: Sendable, Equatable, Codable {
  public var complicationLine: ArcWatchComplicationLine
  public var enabledHapticEvents: Set<ArcWatchHapticEvent>
  public var staleSyncThresholdSeconds: TimeInterval

  public init(
    complicationLine: ArcWatchComplicationLine = .txDestination,
    enabledHapticEvents: Set<ArcWatchHapticEvent> = Set(ArcWatchHapticEvent.allCases),
    staleSyncThresholdSeconds: TimeInterval = ArcWatchSnapshotConstants.defaultStaleSyncThresholdSeconds
  ) {
    self.complicationLine = complicationLine
    self.enabledHapticEvents = enabledHapticEvents
    self.staleSyncThresholdSeconds = max(5, staleSyncThresholdSeconds)
  }

  public static let labDefault = ArcWatchCompanionPreferences()

  public func shouldHaptic(for event: ArcWatchHapticEvent) -> Bool {
    enabledHapticEvents.contains(event)
  }
}