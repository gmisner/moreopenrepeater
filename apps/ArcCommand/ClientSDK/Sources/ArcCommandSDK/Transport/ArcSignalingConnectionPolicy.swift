import Foundation

/// Lab/network signaling bind rules (ADR 0019) — validated before Bearer is placed on the wire.
public struct ArcSignalingConnectionPolicy: Sendable, Hashable {
  public var hubBaseURL: URL
  /// Pinned Hub leaf certificate or trust-anchor PEM/DER for WSS verification (networked lab).
  public var pinnedCAData: Data?
  /// When set, signaling must use this TCP port (profile-approved separate from hub management port).
  public var approvedSignalingPort: Int?
  /// Clear `ws://` only when explicitly enabled for automated tests.
  public var allowLoopbackClearWebSocket: Bool
  /// Gate clear WS to synthetic lab credentials (not production OIDC).
  public var syntheticTestCredentials: Bool

  public init(
    hubBaseURL: URL,
    pinnedCAData: Data? = nil,
    approvedSignalingPort: Int? = nil,
    allowLoopbackClearWebSocket: Bool = false,
    syntheticTestCredentials: Bool = false
  ) {
    self.hubBaseURL = hubBaseURL
    self.pinnedCAData = pinnedCAData
    self.approvedSignalingPort = approvedSignalingPort
    self.allowLoopbackClearWebSocket = allowLoopbackClearWebSocket
    self.syntheticTestCredentials = syntheticTestCredentials
  }

  public static func isLoopbackHost(_ host: String?) -> Bool {
    guard let host else { return false }
    let h = host.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
    if h == "localhost" { return true }
    if h == "::1" || h == "[::1]" { return true }
    guard let octets = strictIPv4Octets(h), octets[0] == 127 else { return false }
    return true
  }

  /// Decimal dotted IPv4 only (rejects zone IDs, mapped IPv6, and noncanonical leading zeros).
  static func strictIPv4Octets(_ host: String) -> [UInt8]? {
    let parts = host.split(separator: ".", omittingEmptySubsequences: false)
    guard parts.count == 4 else { return nil }
    var octets = [UInt8]()
    for part in parts {
      guard !part.isEmpty, part.allSatisfy(\.isNumber) else { return nil }
      if part.count > 1, part.first == "0" { return nil }
      guard let value = UInt16(part), value <= 255 else { return nil }
      octets.append(UInt8(value))
    }
    return octets
  }

  /// Reject unapproved OIDC redirect URIs (app-controlled allowlist only).
  public static func redirectURIApproved(_ redirect: URL) -> Bool {
    ArcOIDCApprovedRedirects.registry.contains(redirect.absoluteString)
  }

  /// Host/scheme/port bind only — used with discovery trust before Bearer.
  public func validateApprovedSignalingAuthority(_ signalingURL: URL) throws {
    guard Self.signalingAuthorityMatchesApproved(
      signaling: signalingURL,
      hubBase: hubBaseURL,
      approvedSignalingPort: approvedSignalingPort
    ) else {
      throw ArcSignalingTransportError.signalingOriginMismatch
    }
  }

  public func validateSignalingEndpoint(_ signalingURL: URL) throws {
    let scheme = signalingURL.scheme?.lowercased()
    switch scheme {
    case "wss":
      guard pinnedCAData != nil else {
        throw ArcSignalingTransportError.tlsPinningRequired
      }
    case "ws":
      guard allowLoopbackClearWebSocket, syntheticTestCredentials else {
        throw ArcSignalingTransportError.clearWebSocketNotOptIn
      }
      guard Self.isLoopbackHost(signalingURL.host) else {
        throw ArcSignalingTransportError.clearWebSocketNotLoopback
      }
    default:
      throw ArcSignalingTransportError.signalingSchemeRejected
    }
    try validateApprovedSignalingAuthority(signalingURL)
  }

  static func signalingAuthorityMatchesApproved(
    signaling: URL,
    hubBase: URL,
    approvedSignalingPort: Int?
  ) -> Bool {
    guard let signalHost = signaling.host?.lowercased(),
          let hubHost = hubBase.host?.lowercased(),
          signalHost == hubHost
    else {
      return false
    }
    switch (hubBase.scheme?.lowercased(), signaling.scheme?.lowercased()) {
    case ("https", "wss"), ("http", "ws"):
      break
    default:
      return false
    }
    let expectedPort = approvedSignalingPort ?? effectivePort(for: hubBase)
    let signalPort = effectivePort(for: signaling)
    guard let expectedPort, let signalPort else { return false }
    return expectedPort == signalPort
  }

  static func effectivePort(for url: URL) -> Int? {
    if let port = url.port { return port }
    switch url.scheme?.lowercased() {
    case "https", "wss": return 443
    case "http", "ws": return 80
    default: return nil
    }
  }
}

public enum ArcOIDCApprovedRedirects {
  public static let registry: Set<String> = [
    "com.mor.arccommand:/oauth",
    "https://auth.lab.mor/arc-command/oauth/callback",
  ]
}