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
    var request = URLRequest(url: url)
    request.setValue(bearer, forHTTPHeaderField: "Authorization")
    let task = session.webSocketTask(with: request)
    _ = await socket.replaceAndStartReader(task: task)
  }

  public func send(_ data: Data) async throws {
    try await socket.send(data)
  }

  public func receive() async throws -> Data {
    for _ in 0..<5_000 {
      if await socket.readerStoppedForActiveGeneration() {
        throw ArcSignalingTransportError.readerStopped
      }
      if let data = await socket.receiveNonblocking() {
        return data
      }
      if await socket.readerStoppedForActiveGeneration() {
        throw ArcSignalingTransportError.readerStopped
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

  public func readerStoppedForActiveGeneration() async -> Bool {
    await socket.readerStoppedForActiveGeneration()
  }

}

extension ArcWebSocketSignalingTransport: ArcSignalingBufferedTransport {}

public protocol ArcSignalingBufferedTransport: ArcSignalingTransport {
  func receiveNonblocking() async -> Data?
  func readerStoppedForActiveGeneration() async -> Bool
}

public extension ArcSignalingBufferedTransport {
  func readerStoppedForActiveGeneration() async -> Bool { false }
}

actor SocketBox {
  private var task: URLSessionWebSocketTask?
  private var readerTask: Task<Void, Never>?
  private var generation: UInt64 = 0
  private var inbound = BoundedQueue<Data>(capacity: 128)
  private var readerStoppedGeneration: UInt64?
  private var attachedReaderGeneration: UInt64?

  @discardableResult
  func replaceAndStartReader(task: URLSessionWebSocketTask) -> UInt64 {
    readerTask?.cancel()
    readerTask = nil
    self.task?.cancel(with: .goingAway, reason: nil)
    generation &+= 1
    let current = generation
    self.task = task
    inbound.removeAll()
    readerStoppedGeneration = nil
    attachedReaderGeneration = nil
    task.resume()
    readerTask = Task.detached { [task, current] in
      await self.readLoop(task: task, generation: current)
    }
    return current
  }

  #if DEBUG
  /// Regression-only surface mirroring the pre-atomic two-call install (tests).
  @discardableResult
  func lab_splitReplaceOnly(task: URLSessionWebSocketTask) -> UInt64 {
    readerTask?.cancel()
    readerTask = nil
    self.task?.cancel(with: .goingAway, reason: nil)
    generation &+= 1
    let current = generation
    self.task = task
    inbound.removeAll()
    readerStoppedGeneration = nil
    attachedReaderGeneration = nil
    task.resume()
    return current
  }

  func lab_splitStartReader(generation: UInt64) {
    readerTask?.cancel()
    guard let task else { return }
    readerTask = Task.detached { [task, generation] in
      await self.readLoop(task: task, generation: generation)
    }
  }
  #endif

  /// Test probe: read loop generation currently installed for `generation`.
  func lab_readerAttachedToCurrentGeneration() -> Bool {
    attachedReaderGeneration == generation
  }

  func readerStoppedForActiveGeneration() -> Bool {
    readerStoppedGeneration == generation
  }

  private func readLoop(task: URLSessionWebSocketTask, generation: UInt64) async {
    attachedReaderGeneration = generation
    defer {
      if attachedReaderGeneration == generation {
        attachedReaderGeneration = nil
      }
    }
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
        if self.generation == generation {
          readerStoppedGeneration = generation
        }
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
    readerStoppedGeneration = nil
    if let task {
      task.cancel(with: .goingAway, reason: nil)
    }
    task = nil
  }
}