import Foundation
@testable import ArcCommandWatchIndependentRead

actor MockArcWatchHTTPTransport: ArcWatchHTTPTransport {
    private var handlers: [String: (URLRequest) throws -> ArcWatchHTTPResponse] = [:]
    private(set) var recordedRequests: [URLRequest] = []

    func register(pathSuffix: String, handler: @escaping @Sendable (URLRequest) throws -> ArcWatchHTTPResponse) {
        handlers[pathSuffix] = handler
    }

    func data(for request: URLRequest) async throws -> ArcWatchHTTPResponse {
        guard let url = request.url else { throw ArcWatchHTTPError.invalidURL }
        recordedRequests.append(request)
        let path = url.path
        guard let handler = handlers.first(where: { path.hasSuffix($0.key) })?.value else {
            return ArcWatchHTTPResponse(statusCode: 404, body: Data())
        }
        return try handler(request)
    }
}

func loadWatchFixture(_ name: String) throws -> Data {
    let base = name.replacingOccurrences(of: ".json", with: "")
    guard let url = Bundle.module.url(forResource: base, withExtension: "json", subdirectory: "Fixtures") else {
        throw NSError(domain: "WatchIndependentReadTests", code: 1)
    }
    return try Data(contentsOf: url)
}