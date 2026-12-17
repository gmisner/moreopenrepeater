import Foundation

public struct ArcWatchHTTPResponse: Sendable {
    public var statusCode: Int
    public var body: Data
    public var headers: [String: String]

    public init(statusCode: Int, body: Data, headers: [String: String] = [:]) {
        self.statusCode = statusCode
        self.body = body
        self.headers = headers
    }
}

public enum ArcWatchHTTPError: Error, Sendable, Equatable {
    case invalidURL
    case transportFailed
    case httpStatus(Int)
    case emptyBody
}

/// Injectable HTTP seam for macOS `swift test` (mock `URLSession` behavior).
public protocol ArcWatchHTTPTransport: Sendable {
    func data(for request: URLRequest) async throws -> ArcWatchHTTPResponse
}

public struct URLSessionArcWatchHTTPTransport: ArcWatchHTTPTransport {
  private let session: URLSession

  public init(session: URLSession = .shared) {
    self.session = session
  }

  public func data(for request: URLRequest) async throws -> ArcWatchHTTPResponse {
    let (data, response) = try await session.data(for: request)
    guard let http = response as? HTTPURLResponse else {
      throw ArcWatchHTTPError.transportFailed
    }
    var headers: [String: String] = [:]
    for (key, value) in http.allHeaderFields {
      if let k = key as? String, let v = value as? String {
        headers[k.lowercased()] = v
      }
    }
    return ArcWatchHTTPResponse(statusCode: http.statusCode, body: data, headers: headers)
  }
}