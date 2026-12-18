import Foundation

/// Single-reader WSS/loopback-WS signaling transport for lab Hub (#597).
public final class ArcWebSocketSignalingTransport: ArcSignalingTransport, @unchecked Sendable {
  private let policy: ArcSignalingConnectionPolicy
  private let tlsDelegate: ArcSignalingTLSDelegate?
  private let session: URLSession
  private let socket = SocketBox()

  public init(policy: ArcSignalingConnectionPolicy) {
    self.policy = policy
    let config = URLSessionConfiguration.ephemeral
    config.timeoutIntervalForRequest = 30
    config.waitsForConnectivity = false
    if let pinned = policy.pinnedCAData {
      let delegate = ArcSignalingTLSDelegate(pinnedCAData: pinned)
      self.tlsDelegate = delegate
      self.session = URLSession(configuration: config, delegate: delegate, delegateQueue: nil)
    } else {
      self.tlsDelegate = nil
      self.session = URLSession(configuration: config)
    }
  }

  deinit {
    session.invalidateAndCancel()
  }

  public func connect(url: URL, options: ArcSignalingConnectOptions) async throws {
    try policy.validateSignalingEndpoint(url)
    guard options.profileAuthorized else {
      throw ArcSessionError.authFailed
    }
    guard let bearer = options.bearerAuthorization else {
      throw ArcSessionError.authFailed
    }
    await socket.shutdown()
    var request = URLRequest(url: url)
    request.setValue(bearer, forHTTPHeaderField: "Authorization")
    let task = session.webSocketTask(with: request)
    let generation = await socket.attach(task: task)
    await socket.startReader(generation: generation)
  }

  public func send(_ data: Data) async throws {
    try await socket.send(data)
  }

  public func receive() async throws -> Data {
    for _ in 0..<5_000 {
      if let data = await socket.receiveNonblocking() {
        return data
      }
      try await Task.sleep(for: .milliseconds(5))
    }
    throw ArcSessionError.transportTimeout
  }

  public func disconnect() async {
    await socket.shutdown()
  }

  public func receiveNonblocking() async -> Data? {
    await socket.receiveNonblocking()
  }

}

extension ArcWebSocketSignalingTransport: ArcSignalingBufferedTransport {}

public protocol ArcSignalingBufferedTransport: ArcSignalingTransport {
  func receiveNonblocking() async -> Data?
}

private actor SocketBox {
  private var task: URLSessionWebSocketTask?
  private var readerTask: Task<Void, Never>?
  private var generation: UInt64 = 0
  private var inbound = BoundedQueue<Data>(capacity: 128)

  func attach(task: URLSessionWebSocketTask) -> UInt64 {
    generation &+= 1
    self.task = task
    inbound.removeAll()
    task.resume()
    return generation
  }

  func startReader(generation: UInt64) {
    readerTask?.cancel()
    guard let task else { return }
    readerTask = Task.detached { [task, generation] in
      await self.readLoop(task: task, generation: generation)
    }
  }

  private func readLoop(task: URLSessionWebSocketTask, generation: UInt64) async {
    while !Task.isCancelled {
      guard self.generation == generation else { return }
      do {
        let message = try await task.receive()
        guard self.generation == generation else { return }
        let data: Data
        switch message {
        case .string(let text):
          data = Data(text.utf8)
        case .data(let raw):
          data = raw
        @unknown default:
          continue
        }
        inbound.enqueue(data)
      } catch {
        return
      }
    }
  }

  func send(_ data: Data) async throws {
    guard let task else { throw ArcSignalingTransportError.notConnected }
    let text = String(decoding: data, as: UTF8.self)
    try await task.send(.string(text))
  }

  func receiveNonblocking() -> Data? {
    inbound.dequeue()
  }

  func shutdown() {
    readerTask?.cancel()
    readerTask = nil
    generation &+= 1
    inbound.removeAll()
    if let task {
      task.cancel(with: .goingAway, reason: nil)
    }
    task = nil
  }
}