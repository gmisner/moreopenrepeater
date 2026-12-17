import ArcCommandSDK
import ArcCommandWatchCompanion
import Foundation

/// Publishes bounded Watch snapshots from an iPhone lab session (#539). Read-only; no TX on Watch.
@MainActor
public struct OperatorWatchLabBridge {
  public let publisher: ArcWatchSnapshotPublisher
  private let preferences: ArcWatchCompanionPreferences

  public init(
    transport: ArcWatchApplicationContextTransport,
    preferences: ArcWatchCompanionPreferences = .labDefault
  ) {
    publisher = ArcWatchSnapshotPublisher(transport: transport)
    self.preferences = preferences
  }

  public var labPreferences: ArcWatchCompanionPreferences { preferences }

  public func publish(
    session: OperatorLabEnvironment.Session,
    monitorController: ArcMonitorController?,
    historyStore: ArcTransmissionHistoryStore?,
    profileID: String?,
    iphoneLink: ArcWatchIPhoneLinkFlag = .connected,
    now: Date
  ) throws {
    let snapshot = ArcWatchPhoneProjection.project(
      sessionSnapshot: session.sessionStore.snapshot,
      directory: session.directoryStore,
      monitorController: monitorController,
      historyStore: historyStore,
      profileID: profileID,
      iphoneLink: iphoneLink,
      sessionCleared: false,
      now: now
    )
    try publisher.publish(snapshot)
  }

  public func publishLogoutClear(now: Date) throws {
    try publisher.publishCleared(emittedAt: now)
  }

  public func publishProfileSwitchClear(now: Date) throws {
    try publisher.publishCleared(emittedAt: now)
  }

  public func publishLeaseExpiryClear(now: Date) throws {
    try publisher.publishCleared(emittedAt: now)
  }
}