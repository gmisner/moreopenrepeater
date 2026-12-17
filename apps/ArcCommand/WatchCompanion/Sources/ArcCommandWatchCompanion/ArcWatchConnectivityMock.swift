import Foundation

public protocol ArcWatchApplicationContextTransport: Sendable {
  func updateApplicationContext(_ context: [String: Any]) throws
}

/// In-memory paired transport for lab tests (#539).
public final class ArcWatchConnectivityMock: ArcWatchApplicationContextTransport, @unchecked Sendable {
  public private(set) var lastPublishedContext: [String: Any] = [:]
  public var onContextUpdated: (([String: Any]) -> Void)?

  public init() {}

  public func updateApplicationContext(_ context: [String: Any]) throws {
    lastPublishedContext = context
    onContextUpdated?(context)
  }
}

public final class ArcWatchConnectivityReceiver: @unchecked Sendable {
  public private(set) var snapshot: ArcWatchSnapshot?
  public private(set) var lastContextReceivedAt: Date?
  public private(set) var lastError: ArcWatchSnapshotCodecError?

  public init() {}

  public func applyApplicationContext(_ context: [String: Any], receivedAt: Date) {
    do {
      snapshot = try ArcWatchSnapshotCodec.decode(context)
      lastContextReceivedAt = receivedAt
      lastError = nil
    } catch let error as ArcWatchSnapshotCodecError {
      lastError = error
    } catch {
      lastError = .invalidRoot
    }
  }

  public func presentation(
    now: Date,
    preferences: ArcWatchCompanionPreferences = .labDefault
  ) -> ArcWatchCompanionPresentation {
    ArcWatchPresentationEngine.derive(
      snapshot: snapshot,
      lastContextReceivedAt: lastContextReceivedAt,
      now: now,
      preferences: preferences
    )
  }
}

public struct ArcWatchSnapshotPublisher: Sendable {
  public var transport: ArcWatchApplicationContextTransport

  public init(transport: ArcWatchApplicationContextTransport) {
    self.transport = transport
  }

  public func publish(_ snapshot: ArcWatchSnapshot) throws {
    let context = ArcWatchSnapshotCodec.applicationContext(from: snapshot)
    try transport.updateApplicationContext(context)
  }

  public func publishCleared(emittedAt: Date) throws {
    try transport.updateApplicationContext(ArcWatchSnapshotCodec.clearedContext(emittedAt: emittedAt))
  }
}