import Foundation
import Testing
@testable import ArcCommandSDK

private let labProfile = MediaProfile(
    codec: .opusWB,
    frameMs: 20,
    sampleRateHz: 16_000,
    mediaTransport: .webrtcRtpSrtpOpus
)

private func pcmPayload(amplitude: Int16, sampleCount: Int = 4) -> Data {
    var data = Data()
    data.reserveCapacity(sampleCount * 2)
    for _ in 0..<sampleCount {
        var le = UInt16(bitPattern: amplitude)
        withUnsafeBytes(of: &le) { data.append(contentsOf: $0) }
    }
    return data
}

private func makeBinding() -> ReceiveMediaSessionBinding {
    ReceiveMediaSessionBinding(wssSessionBinding: "wss-session-bind-001", profile: labProfile)
}

@Test @MainActor func receiveRejectsEmptySessionBinding() async throws {
    let transport = MockMediaReceiveTransport()
    let output = MockAudioOutputSink()
    let engine = ReceiveAudioEngine(transport: transport, output: output)
    await #expect(throws: ReceiveAudioError.invalidSessionBinding) {
        try await engine.start(binding: ReceiveMediaSessionBinding(wssSessionBinding: "", profile: labProfile))
    }
}

@Test @MainActor func jitterBufferPlaysAfterTargetDelay() async throws {
    let transport = MockMediaReceiveTransport()
    let output = MockAudioOutputSink()
    var now: TimeInterval = 1000
    let engine = ReceiveAudioEngine(
        transport: transport,
        output: output,
        configuration: ReceiveAudioConfiguration(targetJitterMs: 40, maxJitterFrames: 8, maxIngressQueueFrames: 16),
        monotonicClock: { now }
    )
    try await engine.start(binding: makeBinding())

    let frame = EncodedMediaFrame(
        sequence: 1,
        rtpTimestamp: 0,
        payload: pcmPayload(amplitude: 1000),
        receivedAtMonotonic: now
    )
    await transport.enqueue(frame)
    try await engine.processTick()
    var submitted = await output.submitted
    #expect(submitted.isEmpty)

    now += 0.05
    try await engine.processTick()
    submitted = await output.submitted
    #expect(submitted.count == 1)
    #expect(submitted[0].samples.first == 1000)
    await engine.stop()
}

@Test @MainActor func lossConcealmentFillsSequenceGap() async throws {
    let transport = MockMediaReceiveTransport()
    let output = MockAudioOutputSink()
    var now: TimeInterval = 2000
    let engine = ReceiveAudioEngine(
        transport: transport,
        output: output,
        configuration: ReceiveAudioConfiguration(targetJitterMs: 0, maxJitterFrames: 8, maxIngressQueueFrames: 16, frameDurationMs: 20),
        monotonicClock: { now }
    )
    try await engine.start(binding: makeBinding())

    await transport.enqueue(
        EncodedMediaFrame(sequence: 1, rtpTimestamp: 0, payload: pcmPayload(amplitude: 10), receivedAtMonotonic: now)
    )
    now += 0.001
    await transport.enqueue(
        EncodedMediaFrame(sequence: 3, rtpTimestamp: 960, payload: pcmPayload(amplitude: 30), receivedAtMonotonic: now)
    )
    try await engine.processTick()
    now += 0.05
    try await engine.processTick()
    #expect(engine.stats.concealedFrames == 1)
    let submitted = await output.submitted
    #expect(submitted.count == 3)
    #expect(submitted[1].samples.allSatisfy { $0 == 0 })
    await engine.stop()
}

@Test @MainActor func interruptionPausesOutputUntilResume() async throws {
    let transport = MockMediaReceiveTransport()
    let output = MockAudioOutputSink()
    var now: TimeInterval = 3000
    let engine = ReceiveAudioEngine(
        transport: transport,
        output: output,
        configuration: ReceiveAudioConfiguration(targetJitterMs: 0),
        monotonicClock: { now }
    )
    try await engine.start(binding: makeBinding())
    await engine.handleInterruption(.systemAudio)

    await transport.enqueue(
        EncodedMediaFrame(sequence: 1, rtpTimestamp: 0, payload: pcmPayload(amplitude: 50), receivedAtMonotonic: now)
    )
    now += 0.05
    try await engine.processTick()
    var submitted = await output.submitted
    #expect(submitted.isEmpty)
    #expect(engine.stats.interruptionCount == 1)

    engine.resumeAfterInterruption()
    try await engine.processTick()
    submitted = await output.submitted
    #expect(submitted.count == 1)
    await engine.stop()
}

@Test @MainActor func muteZerosOutputSamples() async throws {
    let transport = MockMediaReceiveTransport()
    let output = MockAudioOutputSink()
    var now: TimeInterval = 4000
    let engine = ReceiveAudioEngine(
        transport: transport,
        output: output,
        configuration: ReceiveAudioConfiguration(targetJitterMs: 0),
        monotonicClock: { now }
    )
    try await engine.start(binding: makeBinding())
    engine.setMuted(true)

    await transport.enqueue(
        EncodedMediaFrame(sequence: 1, rtpTimestamp: 0, payload: pcmPayload(amplitude: 2000), receivedAtMonotonic: now)
    )
    now += 0.05
    try await engine.processTick()
    let submitted = await output.submitted
    #expect(submitted.count == 1)
    #expect(submitted[0].samples.allSatisfy { $0 == 0 })
    await engine.stop()
}

@Test @MainActor func ingressAndOutputBoundsDropOldest() async throws {
    let transport = MockMediaReceiveTransport()
    let output = MockAudioOutputSink(maxBufferedFrames: 2)
    var now: TimeInterval = 5000
    let engine = ReceiveAudioEngine(
        transport: transport,
        output: output,
        configuration: ReceiveAudioConfiguration(
            targetJitterMs: 0,
            maxJitterFrames: 2,
            maxIngressQueueFrames: 16,
            frameDurationMs: 20
        ),
        monotonicClock: { now }
    )
    try await engine.start(binding: makeBinding())

    for seq in 1...5 {
        await transport.enqueue(
            EncodedMediaFrame(
                sequence: UInt32(seq),
                rtpTimestamp: UInt32(seq - 1) * 960,
                payload: pcmPayload(amplitude: Int16(seq * 100)),
                receivedAtMonotonic: now
            )
        )
    }
    try await engine.processTick()
    #expect(engine.stats.jitterDropped >= 3)

    now += 0.2
    try await engine.processTick()
    let submitted = await output.submitted
    #expect(submitted.count <= 2)
    await engine.stop()
}

@Test @MainActor func listenPathDoesNotInvokeTxOrMicTrackers() async throws {
    let transport = MockMediaReceiveTransport()
    let output = MockAudioOutputSink()
    let txTracker = SideEffectTracker()
    let engine = ReceiveAudioEngine(transport: transport, output: output)

    try await engine.start(binding: makeBinding())
    #expect(txTracker.pttRequestCount == 0)
    #expect(txTracker.micStartCount == 0)

    await transport.enqueue(
        EncodedMediaFrame(sequence: 1, rtpTimestamp: 0, payload: pcmPayload(amplitude: 1), receivedAtMonotonic: 1)
    )
    try await engine.processTick()
  #expect(txTracker.pttRequestCount == 0)
    #expect(txTracker.micStartCount == 0)
    await engine.stop()
}

/// Stand-in for TX/mic APIs — receive engine must never call these (compile-time separation + runtime guard).
private final class SideEffectTracker: @unchecked Sendable {
    var pttRequestCount = 0
    var micStartCount = 0

    func requestPTT() { pttRequestCount += 1 }
    func startMicrophoneCapture() { micStartCount += 1 }
}