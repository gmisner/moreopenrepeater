import Foundation

/// Lab/network signaling bind rules (ADR 0019) — validated before Bearer is placed on the wire.
public struct ArcSignalingConnectionPolicy: Sendable, Hashable {
  public var hubBaseURL: URL
  /// Pinned CA / Hub certificate PEM for WSS verification (networked lab).
  public var pinnedCAData: Data?
  /// Clear `ws://` only when explicitly enabled for automated tests.
  public var allowLoopbackClearWebSocket: Bool
  /// Gate clear WS to synthetic lab credentials (not production OIDC).
  public var syntheticTestCredentials: Bool

  public init(
    hubBaseURL: URL,
    pinnedCAData: Data? = nil,
    allowLoopbackClearWebSocket: Bool = false,
    syntheticTestCredentials: Bool = false
  ) {
    self.hubBaseURL = hubBaseURL
    self.pinnedCAData = pinnedCAData
    self.allowLoopbackClearWebSocket = allowLoopbackClearWebSocket
    self.syntheticTestCredentials = syntheticTestCredentials
  }

  public static func isLoopbackHost(_ host: String?) -> Bool {
    guard let host else { return false }
    let h = host.lowercased()
    if h == "localhost" || h == "127.0.0.1" || h == "::1" {
      return true
    }
    if h.hasPrefix("[::1]") { return true }
    if h.hasPrefix("::ffff:127.") { return true }
    let v4 = h.split(separator: ".").compactMap { UInt8($0) }
    if v4.count == 4, v4[0] == 127 {
      return true
    }
    return false
  }

  /// Reject unapproved OIDC redirect URIs (app-controlled allowlist only).
  public static func redirectURIApproved(_ redirect: URL) -> Bool {
    let absolute = redirect.absoluteString
    if ArcOIDCApprovedRedirects.registry.contains(absolute) {
      return true
    }
  if let scheme = redirect.scheme?.lowercased(), scheme == "com.mor.arccommand" {
      return redirect.host == "oauth" || redirect.path == "/oauth"
    }
    return false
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
    guard Self.signalingOriginMatchesHubBase(signaling: signalingURL, hubBase: hubBaseURL) else {
      throw ArcSignalingTransportError.signalingOriginMismatch
    }
  }

  static func signalingOriginMatchesHubBase(signaling: URL, hubBase: URL) -> Bool {
    guard let signalHost = signaling.host?.lowercased(),
          let hubHost = hubBase.host?.lowercased(),
          signalHost == hubHost
    else {
      return false
    }
    switch (hubBase.scheme?.lowercased(), signaling.scheme?.lowercased()) {
    case ("https", "wss"), ("http", "ws"):
      return true
    default:
      return false
    }
  }
}

public enum ArcOIDCApprovedRedirects {
  public static let registry: Set<String> = [
    "com.mor.arccommand:/oauth",
    "https://auth.lab.mor/arc-command/oauth/callback",
  ]
}