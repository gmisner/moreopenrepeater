import Foundation

/// Inbound media bytes after WebRTC (production) or lab fixture replay. No transmit path.
public protocol ArcMediaReceiveTransport: Sendable {
    /// `sessionBinding` must match authenticated WSS session; lab mocks accept any non-empty binding.
    func connect(binding: ReceiveMediaSessionBinding) async throws
    func disconnect() async
    /// Non-blocking; `nil` when no frame is available yet.
    func receiveEncodedFrame() async throws -> EncodedMediaFrame?
}

/// Decodes handset-wire Opus (production) or diagnostic PCM fixtures (CI).
public protocol ArcMediaDecoder: Sendable {
    func decode(_ frame: EncodedMediaFrame, profile: MediaProfile) throws -> PCMFrame
}

public protocol LossConcealmentStrategy: Sendable {
    func concealedPayload(missingSequence: UInt32, profile: MediaProfile) -> Data?
}

public enum AudioOutputRoute: String, Sendable, CaseIterable {
    case speaker
    case receiver
    case bluetooth
    case wired
}

public protocol AudioRouteController: Sendable {
    func currentRoute() async -> AudioOutputRoute
    func selectRoute(_ route: AudioOutputRoute) async throws
}

/// Playback sink (speaker) only — no microphone capture.
public protocol AudioOutputSink: Sendable {
    func submit(_ frame: PCMFrame) async
    func flush() async
    func reset() async
}

public struct FixedAudioRouteController: AudioRouteController, Sendable {
    private let route: AudioOutputRoute

    public init(route: AudioOutputRoute = .speaker) {
        self.route = route
    }

    public func currentRoute() async -> AudioOutputRoute { route }

    public func selectRoute(_ route: AudioOutputRoute) async throws {
        guard route == self.route else {
            throw ReceiveAudioError.routeNotAvailable(route)
        }
    }
}

public enum ReceiveAudioError: Error, Equatable, Sendable {
    case invalidSessionBinding
    case transportNotConnected
    case decodeFailed
    case routeNotAvailable(AudioOutputRoute)
}