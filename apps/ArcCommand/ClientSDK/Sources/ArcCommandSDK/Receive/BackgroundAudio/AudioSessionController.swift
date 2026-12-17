import Foundation

/// Receive-only background audio lifecycle (#533). Protocol-injected for CI; no mic, PTT, or TX.
@MainActor
public final class AudioSessionController {
    public private(set) var activeMode: ArcReceiveBackgroundAudioMode?
    public private(set) var lifecycle: ArcReceiveBackgroundAudioLifecycle = .inactive
    public private(set) var telemetry = ArcReceiveBackgroundAudioTelemetry()

    public var resumePolicy: ArcReceiveBackgroundAudioResumePolicy
    private let session: any AudioSessionActivating
    private var eventSource: (any AudioSessionEventSource)?
    private weak var receiveEngine: ReceiveAudioEngine?
    private var receivesInBackground = false

    public init(
        session: any AudioSessionActivating,
        eventSource: (any AudioSessionEventSource)? = nil,
        resumePolicy: ArcReceiveBackgroundAudioResumePolicy = .receiveOnlySpike
    ) {
        self.session = session
        self.eventSource = eventSource
        self.resumePolicy = resumePolicy
        wireEventSource(eventSource)
    }

    public func bind(receiveEngine: ReceiveAudioEngine) {
        self.receiveEngine = receiveEngine
    }

    public func replaceEventSource(_ source: (any AudioSessionEventSource)?) {
        eventSource?.stopObserving()
        eventSource = source
        wireEventSource(source)
    }

    /// Returns the mode if enabled; throws for unsupported modes (explicit disabled state).
    @discardableResult
    public func requestMode(_ mode: ArcReceiveBackgroundAudioMode) throws -> ArcReceiveBackgroundAudioMode {
        switch ArcReceiveBackgroundAudioModePolicy.status(for: mode) {
        case .enabledForSpike:
            activeMode = mode
            if lifecycle == .explicitlyDisabled {
                lifecycle = .inactive
            }
            return mode
        case let .disabledUnsupported(reason):
            telemetry.rejectedModeRequests += 1
            lifecycle = .explicitlyDisabled
            activeMode = nil
            throw ArcReceiveBackgroundAudioError.modeDisabled(mode, reason: reason)
        }
    }

    public func beginReceivePlayback(background: Bool) async throws {
        _ = try requestMode(.playbackReceiveOnly)
        try await session.setReceivePlaybackActive(true)
        receivesInBackground = background
        lifecycle = background ? .receivingBackground : .receivingForeground
    }

    public func endReceivePlayback() async throws {
        try await session.setReceivePlaybackActive(false)
        receivesInBackground = false
        lifecycle = .inactive
    }

    public func notifyWSSDisconnected() async {
        telemetry.wssDisconnectCount += 1
        guard lifecycle == .receivingForeground || lifecycle == .receivingBackground else { return }
        lifecycle = .waitingForWSSReconnect
        await receiveEngine?.handleInterruption(.sessionSuspended)
    }

    public func notifyWSSReconnected() async {
        guard lifecycle == .waitingForWSSReconnect else { return }
        guard resumePolicy.resumeReceiveAfterWSSReconnect else {
            lifecycle = .interrupted
            return
        }
        await resumeReceivePipeline(kind: .sessionSuspended)
    }

    /// Test seam and notification adapter entry point.
    public func ingest(_ event: AudioSessionNormalizedEvent) async {
        // Receive was never started (or is disabled/ended): system audio events must not wake the engine.
        guard lifecycle != .inactive, lifecycle != .explicitlyDisabled else { return }
        switch event {
        case .interruptionBegan:
            telemetry.interruptionCount += 1
            lifecycle = .interrupted
            await receiveEngine?.handleInterruption(.systemAudio)
        case let .interruptionEnded(shouldResume):
            guard resumePolicy.resumeAfterInterruptionWhenSystemAllows, shouldResume else {
                lifecycle = .interrupted
                return
            }
            await resumeReceivePipeline(kind: .systemAudio)
        case let .routeChanged(reason, _):
            telemetry.routeChangeCount += 1
            _ = reason
            lifecycle = .suspendedForRouteChange
            await receiveEngine?.handleInterruption(.routeChange)
            guard resumePolicy.resumeAfterRouteChange else { return }
            await resumeReceivePipeline(kind: .routeChange)
        case .mediaServicesWereReset:
            telemetry.interruptionCount += 1
            lifecycle = .interrupted
            await receiveEngine?.handleInterruption(.sessionSuspended)
            try? await session.setReceivePlaybackActive(true)
            await resumeReceivePipeline(kind: .sessionSuspended)
        }
    }

    private func resumeReceivePipeline(kind: ReceiveAudioInterruptionKind) async {
        receiveEngine?.resumeAfterInterruption()
        _ = kind
        telemetry.resumeCount += 1
        if lifecycle == .interrupted || lifecycle == .suspendedForRouteChange || lifecycle == .waitingForWSSReconnect {
            lifecycle = receivesInBackground ? .receivingBackground : .receivingForeground
        }
    }

    private func wireEventSource(_ source: (any AudioSessionEventSource)?) {
        guard let source else { return }
        source.onEvent = { [weak self] event in
            Task { @MainActor in
                await self?.ingest(event)
            }
        }
        source.startObserving()
    }
}

/// In-memory session for Swift tests (all platforms).
public actor FakeAudioSessionActivating: AudioSessionActivating {
    public private(set) var isActive = false
    public var route: AudioOutputRoute
    public private(set) var activationCount = 0

    public init(route: AudioOutputRoute = .speaker) {
        self.route = route
    }

    public func setReceivePlaybackActive(_ active: Bool) async throws {
        isActive = active
        activationCount += 1
    }

    public func currentOutputRoute() async -> AudioOutputRoute {
        route
    }
}

/// Manual event injector for unit tests.
public final class FakeAudioSessionEventSource: AudioSessionEventSource, @unchecked Sendable {
    public var onEvent: (@Sendable (AudioSessionNormalizedEvent) -> Void)?

    public init() {}

    public func startObserving() {}

    public func stopObserving() {
        onEvent = nil
    }

    public func inject(_ event: AudioSessionNormalizedEvent) {
        onEvent?(event)
    }
}