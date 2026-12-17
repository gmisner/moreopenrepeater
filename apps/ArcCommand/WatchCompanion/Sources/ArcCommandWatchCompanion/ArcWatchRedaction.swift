import ArcCommandSDK
import Foundation

public enum ArcWatchRedaction {
  private static let forbiddenKeys: Set<String> = {
    var keys = ArcTransmissionHistoryPrivacy.forbiddenMetadataKeys
    keys.formUnion([
      "lease_token",
      "session_lease_token",
      "session_affinity_id",
      "oidc_access_token",
      "oidc_refresh_token",
      "wss_url",
      "signaling_url",
      "sdp",
      "ice",
      "grant_id",
      "grant_token",
      "password",
      "api_key",
      "pin",
    ])
    return keys
  }()

  private static let forbiddenSubstrings = ["bearer ", "password=", "refresh_token", "wss://"]

  /// Removes credential-shaped keys from a plist context before send or after receive.
  public static func scrubApplicationContext(_ input: [String: Any]) -> [String: Any] {
    scrubObject(input, depth: 0) as? [String: Any] ?? [:]
  }

  public static func snapshotContainsForbiddenMaterial(_ snapshot: ArcWatchSnapshot) -> Bool {
    let context = ArcWatchSnapshotCodec.applicationContext(from: snapshot)
  return contextContainsForbidden(context)
  }

  private static func contextContainsForbidden(_ value: Any) -> Bool {
    switch value {
    case let dict as [String: Any]:
      for (key, nested) in dict {
        if forbiddenKeys.contains(normalizeKey(key)) { return true }
        if contextContainsForbidden(nested) { return true }
      }
      return false
    case let array as [Any]:
      return array.contains { contextContainsForbidden($0) }
    case let string as String:
      let lowered = string.lowercased()
      return forbiddenSubstrings.contains { lowered.contains($0) }
    default:
      return false
    }
  }

  private static func scrubObject(_ value: Any, depth: Int) -> Any {
    if depth > 6 { return "[truncated]" }
    switch value {
    case let dict as [String: Any]:
      var out: [String: Any] = [:]
      for (key, nested) in dict {
        if forbiddenKeys.contains(normalizeKey(key)) { continue }
        out[key] = scrubObject(nested, depth: depth + 1)
      }
      return out
    case let array as [Any]:
      return array.prefix(50).map { scrubObject($0, depth: depth + 1) }
    case let string as String:
      var scrubbed = string
      for needle in forbiddenSubstrings where scrubbed.lowercased().contains(needle) {
        scrubbed = "[redacted]"
      }
      if scrubbed.count > 500 {
        return String(scrubbed.prefix(500))
      }
      return scrubbed
    default:
      return value
    }
  }

  private static func normalizeKey(_ key: String) -> String {
    key.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
  }
}