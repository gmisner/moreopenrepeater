import ArcCommandSDK
import Foundation

/// Wires mock Hub receive audio with the background session controller for device lab (#533). Receive-only — no TX.
@MainActor
public enum OperatorBackgroundReceiveLab {
    public struct Session {
        public let audioSession: AudioSessionController
        public let receiveEngine: ReceiveAudioEngine
        public let transport: MockMediaReceiveTransport
    }

    public static func makeReceiveOnlySession(
        eventSource: (any AudioSessionEventSource)? = nil
    ) -> Session {
        let transport = MockMediaReceiveTransport()
        let output = MockAudioOutputSink()
        let sessionActivator = FakeAudioSessionActivating()
        let audioSession = AudioSessionController(session: sessionActivator, eventSource: eventSource)
        let engine = ReceiveAudioEngine(transport: transport, output: output)
        audioSession.bind(receiveEngine: engine)
        return Session(audioSession: audioSession, receiveEngine: engine, transport: transport)
    }
}