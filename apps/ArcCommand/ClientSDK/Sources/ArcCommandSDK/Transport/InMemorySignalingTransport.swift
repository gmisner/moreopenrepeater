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

public struct InMemorySignalingTransport: ArcSignalingTransport {
    private let link: InMemorySignalingLink
    private let role: Role

    public enum Role: Sendable {
        case client
        case hub
    }

    public init(link: InMemorySignalingLink, role: Role) {
        self.link = link
        self.role = role
    }

    public func connect(url: URL) async throws {
        _ = url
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

    public func disconnect() async {}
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