import Foundation
import Testing
@testable import ArcCommandSDK

@Test @MainActor func backgroundAudioRejectsUnsupportedModes() async throws {
    let session = FakeAudioSessionActivating()
    let controller = AudioSessionController(session: session)
    do {
        _ = try controller.requestMode(.pushToTalkFramework)
        Issue.record("Expected modeDisabled for pushToTalkFramework")
    } catch let ArcReceiveBackgroundAudioError.modeDisabled(mode, _) {
        #expect(mode == .pushToTalkFramework)
    }
    #expect(controller.lifecycle == .explicitlyDisabled)
    #expect(controller.telemetry.rejectedModeRequests == 1)
}

@Test @MainActor func backgroundAudioInterruptionPausesAndResumesReceiveEngine() async throws {
    let session = FakeAudioSessionActivating()
    let fakeEvents = FakeAudioSessionEventSource()
    let controller = AudioSessionController(session: session, eventSource: fakeEvents)
    let transport = MockMediaReceiveTransport()
    let output = MockAudioOutputSink()
    let engine = ReceiveAudioEngine(
        transport: transport,
        output: output,
        configuration: ReceiveAudioConfiguration(targetJitterMs: 0)
    )
    controller.bind(receiveEngine: engine)
    try await controller.beginReceivePlayback(background: false)
    try await engine.start(binding: ReceiveMediaSessionBinding(wssSessionBinding: "lab-wss", profile: .labOpus))

    fakeEvents.inject(.interruptionBegan)
    try await Task.sleep(for: .milliseconds(10))
    #expect(controller.lifecycle == .interrupted)
    #expect(engine.stats.interruptionCount == 1)

    fakeEvents.inject(.interruptionEnded(shouldResume: true))
    try await Task.sleep(for: .milliseconds(10))
    #expect(controller.telemetry.resumeCount == 1)
    #expect(controller.lifecycle == .receivingForeground)
}

@Test @MainActor func backgroundAudioWSSDropWaitsThenResumesOnPolicy() async throws {
    let session = FakeAudioSessionActivating()
    let controller = AudioSessionController(session: session)
      let engine = ReceiveAudioEngine(transport: MockMediaReceiveTransport(), output: MockAudioOutputSink())
    controller.bind(receiveEngine: engine)
    try await controller.beginReceivePlayback(background: true)
    await controller.notifyWSSDisconnected()
    #expect(controller.lifecycle == .waitingForWSSReconnect)
    await controller.notifyWSSReconnected()
    #expect(controller.lifecycle == .receivingBackground)
    #expect(controller.telemetry.wssDisconnectCount == 1)
}

@Test @MainActor func backgroundAudioRouteChangeTriggersResumeWhenEnabled() async throws {
    let session = FakeAudioSessionActivating()
    let fakeEvents = FakeAudioSessionEventSource()
    let controller = AudioSessionController(session: session, eventSource: fakeEvents)
  let engine = ReceiveAudioEngine(transport: MockMediaReceiveTransport(), output: MockAudioOutputSink())
    controller.bind(receiveEngine: engine)
    try await controller.beginReceivePlayback(background: true)

    await controller.ingest(.routeChanged(reason: .newDeviceAvailable, previousRoute: .speaker))
    #expect(controller.telemetry.routeChangeCount == 1)
    #expect(controller.telemetry.resumeCount == 1)
}

@Test @MainActor func backgroundAudioEventsIgnoredWhenReceiveNotStarted() async throws {
    let controller = AudioSessionController(session: FakeAudioSessionActivating())
    let engine = ReceiveAudioEngine(transport: MockMediaReceiveTransport(), output: MockAudioOutputSink())
    controller.bind(receiveEngine: engine)

    await controller.ingest(.interruptionEnded(shouldResume: true))
    await controller.ingest(.routeChanged(reason: .newDeviceAvailable, previousRoute: .speaker))
    #expect(controller.lifecycle == .inactive)
    #expect(controller.telemetry.resumeCount == 0)
}

private extension MediaProfile {
    static let labOpus = MediaProfile(
        codec: .opusWB,
        frameMs: 20,
        sampleRateHz: 16_000,
        mediaTransport: .webrtcRtpSrtpOpus
    )
}