import Foundation

/// Listen-only receive pipeline: transport → jitter → decode → gain/mute → output. No mic, PTT, or TX.
@MainActor
public final class ReceiveAudioEngine {
    private let transport: any ArcMediaReceiveTransport
    private let decoder: any ArcMediaDecoder
    private let output: any AudioOutputSink
    private let lossConcealment: any LossConcealmentStrategy
    private let routeController: any AudioRouteController

    private var configuration: ReceiveAudioConfiguration
    private var binding: ReceiveMediaSessionBinding?
    private var ingressQueue = BoundedQueue<EncodedMediaFrame>(capacity: 64)
    private var jitter = JitterBuffer(targetDelayMs: 60, maxFrames: 32)
    private var lastIngressSequence: UInt32?
    private var lastDeliveredSequence: UInt32?
    private var isPausedForInterruption = false
    private var receiveTask: Task<Void, Never>?

    public private(set) var stats = ReceiveAudioStats()
    public var monotonicClock: () -> TimeInterval

    public init(
        transport: any ArcMediaReceiveTransport,
        decoder: any ArcMediaDecoder = FixtureOpusMediaDecoder(),
        output: any AudioOutputSink,
        lossConcealment: any LossConcealmentStrategy = SilenceLossConcealment(),
        routeController: any AudioRouteController = FixedAudioRouteController(),
        configuration: ReceiveAudioConfiguration = ReceiveAudioConfiguration(),
        monotonicClock: @escaping () -> TimeInterval = { ProcessInfo.processInfo.systemUptime }
    ) {
        self.transport = transport
        self.decoder = decoder
        self.output = output
        self.lossConcealment = lossConcealment
        self.routeController = routeController
        self.configuration = configuration
        self.monotonicClock = monotonicClock
        ingressQueue = BoundedQueue(capacity: configuration.maxIngressQueueFrames)
        jitter = JitterBuffer(targetDelayMs: configuration.targetJitterMs, maxFrames: configuration.maxJitterFrames)
    }

    public func start(binding: ReceiveMediaSessionBinding) async throws {
        guard !binding.wssSessionBinding.isEmpty else {
            throw ReceiveAudioError.invalidSessionBinding
        }
        await stop()
        self.binding = binding
        configuration = appliedConfiguration(configuration)
        try await transport.connect(binding: binding)
        isPausedForInterruption = false
        receiveTask = Task { [weak self] in
            await self?.receiveLoop()
        }
    }

    public func stop() async {
        receiveTask?.cancel()
        receiveTask = nil
        await transport.disconnect()
        await output.flush()
        binding = nil
        ingressQueue.removeAll()
        jitter.removeAll()
        lastIngressSequence = nil
        lastDeliveredSequence = nil
        isPausedForInterruption = false
    }

    public func handleInterruption(_ kind: ReceiveAudioInterruptionKind) async {
        _ = kind
        isPausedForInterruption = true
        stats.interruptionCount += 1
        await output.flush()
    }

    public func resumeAfterInterruption() {
        isPausedForInterruption = false
    }

    public func setGain(_ gain: Float) {
        configuration.gain = min(1, max(0, gain))
    }

    public func setMuted(_ muted: Bool) {
        configuration.isMuted = muted
    }

    public func setRoute(_ route: AudioOutputRoute) async throws {
        _ = try await routeController.selectRoute(route)
    }

    /// Deterministic single step for fixture tests (also used by the background loop).
    public func processTick() async throws {
        try await pullIngress()
        try await runPlayout(monotonicNow: monotonicClock())
    }

    private func receiveLoop() async {
        while !Task.isCancelled {
            do {
                try await processTick()
                try await Task.sleep(for: .milliseconds(5))
            } catch {
                break
            }
        }
    }

    private func pullIngress() async throws {
        guard let binding else { return }
        while let frame = try await transport.receiveEncodedFrame() {
            ingressQueue.enqueue(frame)
            stats.ingressDropped = ingressQueue.droppedCount
        }
        while let frame = ingressQueue.dequeue() {
            insertWithLossConcealment(frame, profile: binding.profile)
            stats.jitterDropped = jitter.droppedOverflow
        }
    }

    private func insertWithLossConcealment(_ frame: EncodedMediaFrame, profile: MediaProfile) {
        if let last = lastIngressSequence, frame.sequence > last &+ 1 {
            var expect = last &+ 1
            while expect < frame.sequence {
                if let payload = lossConcealment.concealedPayload(missingSequence: expect, profile: profile) {
                    let rtpStep = UInt32(configuration.frameDurationMs) * UInt32(ReceiveMediaClock.opusRtpClockHz) / 1000
                    let synthetic = EncodedMediaFrame(
                        sequence: expect,
                        rtpTimestamp: frame.rtpTimestamp &- (frame.sequence &- expect) &* rtpStep,
                        payload: payload,
                        receivedAtMonotonic: frame.receivedAtMonotonic
                    )
                    jitter.insert(synthetic)
                    stats.concealedFrames += 1
                }
                expect &+= 1
            }
        }
        lastIngressSequence = frame.sequence
        jitter.insert(frame)
    }

    private func runPlayout(monotonicNow: TimeInterval) async throws {
        guard let binding else { return }
        if isPausedForInterruption { return }
        let ready = jitter.framesReady(monotonicNow: monotonicNow)
        for encoded in ready {
            var pcm = try decoder.decode(encoded, profile: binding.profile)
            lastDeliveredSequence = encoded.sequence
            stats.decodedFrames += 1
            if isPausedForInterruption { continue }
            pcm = applyGainAndMute(pcm)
            await output.submit(pcm)
            stats.outputFrames += 1
        }
    }

    private func applyGainAndMute(_ frame: PCMFrame) -> PCMFrame {
        if configuration.isMuted || configuration.gain <= 0 {
            return PCMFrame(samples: [Int16](repeating: 0, count: frame.samples.count), sampleRateHz: frame.sampleRateHz, sequence: frame.sequence)
        }
        if configuration.gain >= 1 {
            return frame
        }
        let scaled = frame.samples.map { sample in
            Int16(clamping: Int(Double(sample) * Double(configuration.gain)))
        }
        return PCMFrame(samples: scaled, sampleRateHz: frame.sampleRateHz, sequence: frame.sequence)
    }

    private func appliedConfiguration(_ config: ReceiveAudioConfiguration) -> ReceiveAudioConfiguration {
        let copy = config
        ingressQueue = BoundedQueue(capacity: copy.maxIngressQueueFrames)
        jitter = JitterBuffer(targetDelayMs: copy.targetJitterMs, maxFrames: copy.maxJitterFrames)
        return copy
    }
}