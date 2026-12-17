import Foundation

/// ADR 0020 / #580: WatchConnectivity must not authorize TX, renew grants, or carry release intents.
public enum ArcWatchTransmitRelayPolicy {
  public enum Violation: Equatable, Sendable {
    case forbiddenKey(String)
    case transmitMessageKind(String)
  }

  private static let forbiddenKeys: Set<String> = [
    "grant_id",
    "grant_token",
    "tx_grant_id",
    "idempotency_key",
    "wire_nonce",
    "lease_token",
    "session_lease_token",
    "session_affinity_id",
    "hub_grant_session_key",
    "ptt_intent",
    "ptt_hold",
    "tx_request",
    "tx_release",
    "tx_lease_renew",
  ]

  private static let forbiddenKindPrefixes = ["tx."]

  /// Returns the first relay violation in a plist-shaped WatchConnectivity payload, if any.
  public static func relayViolation(in root: [String: Any]) -> Violation? {
    findViolation(in: root, depth: 0)
  }

  public static func assertNoTransmitRelay(in root: [String: Any]) throws {
    if let violation = relayViolation(in: root) {
      throw violation
    }
  }

  private static func findViolation(in value: Any, depth: Int) -> Violation? {
    if depth > 8 { return nil }
    switch value {
    case let dict as [String: Any]:
      for (key, nested) in dict {
        let normalized = normalizeKey(key)
        if forbiddenKeys.contains(normalized) {
          return .forbiddenKey(key)
        }
        if normalized == "kind", let kind = nested as? String {
          for prefix in forbiddenKindPrefixes where kind.hasPrefix(prefix) {
            return .transmitMessageKind(kind)
          }
        }
        if let hit = findViolation(in: nested, depth: depth + 1) {
          return hit
        }
      }
      return nil
    case let array as [Any]:
      for element in array {
        if let hit = findViolation(in: element, depth: depth + 1) {
          return hit
        }
      }
      return nil
    default:
      return nil
    }
  }

  private static func normalizeKey(_ key: String) -> String {
    key.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
  }
}

extension ArcWatchTransmitRelayPolicy.Violation: Error {}