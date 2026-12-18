import Foundation

/// Lab-only signaling wrapper that simulates latency, loss, and drop accounting (#537).
public final class LabInstrumentedSignalingTransport: ArcSignalingTransport, @unchecked Sendable {
    public struct Simulation: Sendable, Equatable {
        public var oneWayLatencyMs: Double
        public var receiveDropProbability: Double
        public var sendQueueDrops: Int

        public init(oneWayLatencyMs: Double = 0, receiveDropProbability: Double = 0, sendQueueDrops: Int = 0) {
            self.oneWayLatencyMs = max(0, oneWayLatencyMs)
            self.receiveDropProbability = min(1, max(0, receiveDropProbability))
            self.sendQueueDrops = max(0, sendQueueDrops)
        }
    }

    private let inner: ArcSignalingTransport
    private let collector: ArcDiagnosticsCollector
    private let now: @Sendable () -> Date
    public var simulation: Simulation {
        didSet { sendDropBudget = simulation.sendQueueDrops }
    }
    private var sendDropBudget: Int
    private var rng: @Sendable () -> Double

    public init(
        inner: ArcSignalingTransport,
        collector: ArcDiagnosticsCollector,
        simulation: Simulation = Simulation(),
        now: @escaping @Sendable () -> Date = { Date() },
        rng: @escaping @Sendable () -> Double = { Double.random(in: 0..<1) }
    ) {
        self.inner = inner
        self.collector = collector
        self.simulation = simulation
        self.sendDropBudget = simulation.sendQueueDrops
        self.now = now
        self.rng = rng
    }

    public func connect(url: URL, options: ArcSignalingConnectOptions) async throws {
        try await inner.connect(url: url, options: options)
    }

    public func send(_ data: Data) async throws {
        let stamp = now()
        if sendDropBudget > 0 {
            sendDropBudget -= 1
            await collector.recordSignalingSend(at: stamp, dropped: true)
            return
        }
        await collector.recordSignalingSend(at: stamp, dropped: false)
        if simulation.oneWayLatencyMs > 0 {
            try await Task.sleep(for: .milliseconds(Int(simulation.oneWayLatencyMs)))
        }
        try await inner.send(data)
    }

    public func receive() async throws -> Data {
        if simulation.receiveDropProbability > 0, rng() < simulation.receiveDropProbability {
            await collector.recordSimulatedSignalingReceiveDrop(at: now())
            throw ArcSessionError.transportTimeout
        }
        if simulation.oneWayLatencyMs > 0 {
            try await Task.sleep(for: .milliseconds(Int(simulation.oneWayLatencyMs)))
        }
        let data = try await inner.receive()
        await collector.recordSignalingReceive(at: now())
        return data
    }

    public func disconnect() async {
        await inner.disconnect()
    }

    /// Lab handshake pump: drain the in-memory link without simulated receive latency.
    public func receiveNonblockingFromInner() async -> Data? {
        if let memory = inner as? InMemorySignalingTransport {
            return await memory.receiveNonblocking()
        }
        if let buffered = inner as? ArcSignalingBufferedTransport {
            return await buffered.receiveNonblocking()
        }
        return nil
    }

    public func readerStoppedForActiveGeneration() async -> Bool {
        if let buffered = inner as? ArcSignalingBufferedTransport {
            return await buffered.readerStoppedForActiveGeneration()
        }
        return false
    }

    public func connectionGeneration() async -> UInt64 {
        if let buffered = inner as? ArcSignalingBufferedTransport {
            return await buffered.connectionGeneration()
        }
        return 0
    }

    public func receiveNonblocking(forConnectionGeneration generation: UInt64) async -> Data? {
        if let buffered = inner as? ArcSignalingBufferedTransport {
            return await buffered.receiveNonblocking(forConnectionGeneration: generation)
        }
        return nil
    }

    public func readerStopped(forConnectionGeneration generation: UInt64) async -> Bool {
        if let buffered = inner as? ArcSignalingBufferedTransport {
            return await buffered.readerStopped(forConnectionGeneration: generation)
        }
        return false
    }

    public func disconnectConnection(generation: UInt64) async {
        if let buffered = inner as? ArcSignalingBufferedTransport {
            await buffered.disconnectConnection(generation: generation)
        }
    }
}

extension LabInstrumentedSignalingTransport: ArcSignalingBufferedTransport {
    public func receiveNonblocking() async -> Data? {
        await receiveNonblockingFromInner()
    }
}