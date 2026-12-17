import Foundation

#if os(iOS)
import AVFoundation
#endif

/// Maps platform audio notifications into normalized events. Lab builds may use `FakeAudioSessionEventSource` only.
public final class AudioSessionNotificationBridge: AudioSessionEventSource, @unchecked Sendable {
    public var onEvent: (@Sendable (AudioSessionNormalizedEvent) -> Void)?

    private var interruptionObserver: NSObjectProtocol?
    private var routeObserver: NSObjectProtocol?
    private var mediaResetObserver: NSObjectProtocol?
    private let notificationCenter: NotificationCenter

    public init(notificationCenter: NotificationCenter = .default) {
        self.notificationCenter = notificationCenter
    }

    public func startObserving() {
        stopObserving()
#if os(iOS)
        interruptionObserver = notificationCenter.addObserver(
            forName: AVAudioSession.interruptionNotification,
            object: AVAudioSession.sharedInstance(),
            queue: .main
        ) { [weak self] note in
            self?.handleInterruption(note)
        }
        routeObserver = notificationCenter.addObserver(
            forName: AVAudioSession.routeChangeNotification,
            object: AVAudioSession.sharedInstance(),
            queue: .main
        ) { [weak self] note in
            self?.handleRouteChange(note)
        }
        mediaResetObserver = notificationCenter.addObserver(
            forName: AVAudioSession.mediaServicesWereResetNotification,
            object: AVAudioSession.sharedInstance(),
            queue: .main
        ) { [weak self] _ in
            self?.onEvent?(.mediaServicesWereReset)
        }
#endif
    }

    public func stopObserving() {
        for token in [interruptionObserver, routeObserver, mediaResetObserver].compactMap({ $0 }) {
            notificationCenter.removeObserver(token)
        }
        interruptionObserver = nil
        routeObserver = nil
        mediaResetObserver = nil
    }

    deinit {
        stopObserving()
    }

#if os(iOS)
    private func handleInterruption(_ note: Notification) {
        guard let info = note.userInfo,
              let typeRaw = info[AVAudioSessionInterruptionTypeKey] as? UInt,
              let type = AVAudioSession.InterruptionType(rawValue: typeRaw)
        else { return }
        switch type {
        case .began:
            onEvent?(.interruptionBegan)
        case .ended:
            var shouldResume = false
            if let optionsRaw = info[AVAudioSessionInterruptionOptionKey] as? UInt {
                let options = AVAudioSession.InterruptionOptions(rawValue: optionsRaw)
                shouldResume = options.contains(.shouldResume)
            }
            onEvent?(.interruptionEnded(shouldResume: shouldResume))
        @unknown default:
            break
        }
    }

    private func handleRouteChange(_ note: Notification) {
        guard let info = note.userInfo,
              let reasonRaw = info[AVAudioSessionRouteChangeReasonKey] as? UInt
        else {
            onEvent?(.routeChanged(reason: .unknown, previousRoute: nil))
            return
        }
        let reason = AudioSessionRouteChangeReason(rawValue: reasonRaw) ?? .unknown
        onEvent?(.routeChanged(reason: reason, previousRoute: nil))
    }
#endif
}

#if os(iOS)
/// Applies spike receive-only session category/mode on device (playback; Bluetooth A2DP output routing is automatic for .playback, no explicit option).
public final class AVAudioSessionReceivePlaybackActivator: AudioSessionActivating, @unchecked Sendable {
    private let session: AVAudioSession

    public init(session: AVAudioSession = .sharedInstance()) {
        self.session = session
    }

    public func setReceivePlaybackActive(_ active: Bool) async throws {
        if active {
            try session.setCategory(.playback, mode: .default, options: [])
            try session.setActive(true, options: [])
        } else {
            try session.setActive(false, options: [.notifyOthersOnDeactivation])
        }
    }

    public func currentOutputRoute() async -> AudioOutputRoute {
        let outputs = session.currentRoute.outputs
        if outputs.contains(where: { $0.portType == .bluetoothA2DP || $0.portType == .bluetoothLE }) {
            return .bluetooth
        }
        if outputs.contains(where: { $0.portType == .headphones || $0.portType == .headsetMic }) {
            return .wired
        }
        if outputs.contains(where: { $0.portType == .builtInSpeaker }) {
            return .speaker
        }
        return .receiver
    }
}
#endif