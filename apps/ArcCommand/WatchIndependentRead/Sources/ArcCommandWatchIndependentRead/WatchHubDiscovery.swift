import Foundation
import ArcCommandSDK

public struct WatchHubDiscoveryDocument: Sendable, Hashable, Codable {
    public static let wellKnownPath = ".well-known/arc-command-hub.json"

    public var hubID: String
    public var oidcIssuer: URL
    /// Lab read path relative to Hub HTTPS base (no WSS).
    public var watchReadSnapshotPath: String

    enum CodingKeys: String, CodingKey {
        case hubID = "hub_id"
        case oidcIssuer = "oidc_issuer"
        case watchReadSnapshotPath = "watch_read_snapshot_path"
    }

    public init(hubID: String, oidcIssuer: URL, watchReadSnapshotPath: String) {
        self.hubID = hubID
        self.oidcIssuer = oidcIssuer
        self.watchReadSnapshotPath = watchReadSnapshotPath
    }

    public func readSnapshotURL(hubBaseURL: URL) -> URL {
        hubBaseURL.appending(path: watchReadSnapshotPath.trimmingCharacters(in: CharacterSet(charactersIn: "/")))
    }

    public func asHubDiscoveryDocument() -> HubDiscoveryDocument {
        HubDiscoveryDocument(
            hubID: hubID,
            signalingURL: URL(string: "wss://lab.invalid/not-used-on-watch-read")!,
            oidcIssuer: oidcIssuer
        )
    }
}

public struct WatchHubDiscoveryClient: Sendable {
  private let http: ArcWatchHTTPTransport

  public init(http: ArcWatchHTTPTransport) {
    self.http = http
  }

  public func fetch(hubBaseURL: URL) async throws -> WatchHubDiscoveryDocument {
    let url = hubBaseURL.appending(path: WatchHubDiscoveryDocument.wellKnownPath)
    var request = URLRequest(url: url)
    request.httpMethod = "GET"
    let response = try await http.data(for: request)
    guard (200 ..< 300).contains(response.statusCode) else {
      throw ArcWatchHTTPError.httpStatus(response.statusCode)
    }
    return try JSONDecoder().decode(WatchHubDiscoveryDocument.self, from: response.body)
  }
}