import Foundation

/// Pair of bounded queues backing a client↔mock-hub signaling link.
public actor InMemorySignalingLink {
    private var clientToHub = BoundedQueue<Data>(capacity: 64)
    private var hubToClient = BoundedQueue<Data>(capacity: 64)

    public init() {}

    public func reset() {
        clientToHub.removeAll()
        hubToClient.removeAll()
    }

    func send(role: InMemorySignalingTransport.Role, data: Data) {
        switch role {
        case .client:
            clientToHub.enqueue(data)
        case .hub:
            hubToClient.enqueue(data)
        }
    }

    func receive(role: InMemorySignalingTransport.Role) -> Data? {
        switch role {
        case .client:
            return hubToClient.dequeue()
        case .hub:
            return clientToHub.dequeue()
        }
    }
}

public final class InMemorySignalingTransport: ArcSignalingTransport, @unchecked Sendable {
    private let link: InMemorySignalingLink
    private let role: Role
    public private(set) var lastBearerAuthorization: String?

    public enum Role: Sendable {
        case client
        case hub
    }

    public init(link: InMemorySignalingLink, role: Role) {
        self.link = link
        self.role = role
        self.lastBearerAuthorization = nil
    }

    public func connect(url: URL, options: ArcSignalingConnectOptions) async throws {
        _ = url
        lastBearerAuthorization = options.bearerAuthorization
    }

    public func send(_ data: Data) async throws {
        await link.send(role: role, data: data)
    }

    public func receive() async throws -> Data {
        for _ in 0..<50 {
            if let data = await link.receive(role: role) {
                return data
            }
            try await Task.sleep(for: .milliseconds(5))
        }
        throw ArcSessionError.transportTimeout
    }

    /// Drains the role's inbound queue without waiting (lab/tests).
    public func receiveNonblocking() async -> Data? {
        await link.receive(role: role)
    }

    public func disconnect() async {
        await link.reset()
    }

    /// Clears queued lab signaling without touching bearer state.
    public func resetLink() async {
        await link.reset()
    }
}

public struct StaticDiscoveryClient: HTTPSDiscoveryClient {
    public var document: HubDiscoveryDocument

    public init(document: HubDiscoveryDocument) {
        self.document = document
    }

    public func fetchDiscovery(baseURL: URL) async throws -> HubDiscoveryDocument {
        _ = baseURL
        return document
    }
}