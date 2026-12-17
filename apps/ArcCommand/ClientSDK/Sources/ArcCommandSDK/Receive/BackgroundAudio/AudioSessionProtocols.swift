import Foundation

/// Activate/deactivate a receive-only playback session (production: `AVAudioSession`; tests: fake).
public protocol AudioSessionActivating: Sendable {
    func setReceivePlaybackActive(_ active: Bool) async throws
    func currentOutputRoute() async -> AudioOutputRoute
}

/// Posts normalized interruption/route events (production: `NotificationCenter`; tests: manual inject).
public protocol AudioSessionEventSource: AnyObject, Sendable {
    var onEvent: (@Sendable (AudioSessionNormalizedEvent) -> Void)? { get set }
    func startObserving()
    func stopObserving()
}

public enum ArcReceiveBackgroundAudioError: Error, Equatable, Sendable {
    case modeDisabled(ArcReceiveBackgroundAudioMode, reason: String)
    case sessionActivationFailed
}

public struct ArcReceiveBackgroundAudioModePolicy {
    public static func status(for mode: ArcReceiveBackgroundAudioMode) -> ArcReceiveBackgroundAudioModeStatus {
        switch mode {
        case .playbackReceiveOnly:
            return .enabledForSpike
        case .pushToTalkFramework:
            return .disabledUnsupported(
                reason: "Requires Push to Talk entitlement (com.apple.developer.push-to-talk) and PTChannelManager; not adopted in RF-free spike."
            )
        case .playAndRecordTransmit:
            return .disabledUnsupported(
                reason: "Microphone / hold-to-talk path is out of scope until ARC-M12 TX fail-safe spike #530."
            )
        case .voipCallKit:
            return .disabledUnsupported(
                reason: "VoIP background mode implies CallKit/PSTN-style telephony; ARC Command uses Hub WebRTC, not cellular VoIP."
            )
        case .ambientMixOnly:
            return .disabledUnsupported(
                reason: "Ambient category does not keep continuous background execution for monitor audio."
            )
        }
    }
}