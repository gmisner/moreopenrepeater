import Foundation

/// Lab-only Watch transmit presentation (#580). Does not imply RF or GPIO.
public enum ArcWatchMockPTTPhase: Equatable, Sendable {
  case idle
  case requesting
  case granted(grantID: String, expiresAt: Date)
  case expiredHold
  case interrupted
}

public enum ArcWatchMockPTTEligibility: Equatable, Sendable {
  case eligible
  case wristDownOrSuspended
  case hubReconnectRequired
  case disabled
}