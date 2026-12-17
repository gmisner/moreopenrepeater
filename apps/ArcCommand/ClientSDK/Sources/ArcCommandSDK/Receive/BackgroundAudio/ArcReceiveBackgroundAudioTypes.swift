import Foundation

/// Lab spike (#533): receive-only background audio policy. No microphone, PTT, or TX paths.
public enum ArcReceiveBackgroundAudioMode: String, Sendable, CaseIterable, Codable {
    /// `AVAudioSession.Category.playback` + `UIBackgroundModes` = `audio` — **only mode enabled** in this spike.
    case playbackReceiveOnly
    /// Apple Push to Talk framework + `com.apple.developer.push-to-talk` entitlement — **disabled** (document only).
    case pushToTalkFramework
    /// `playAndRecord` / mic capture for future hold-to-talk — **disabled** until [#530](https://github.com/gmisner/moreopenrepeater/issues/530).
    case playAndRecordTransmit
    /// `UIBackgroundModes` = `voip` with CallKit — **disabled**; ARC Command is not a VoIP PSTN replacement.
    case voipCallKit
    /// `AVAudioSession.Category.ambient` — **disabled** for sustained monitor; iOS suspends without `audio` background mode.
    case ambientMixOnly
}

public enum ArcReceiveBackgroundAudioModeStatus: Sendable, Equatable {
    case enabledForSpike
    case disabledUnsupported(reason: String)
}

public enum ArcReceiveBackgroundAudioLifecycle: String, Sendable, Equatable {
    case inactive
    case receivingForeground
    case receivingBackground
    case interrupted
    case suspendedForRouteChange
    case waitingForWSSReconnect
    case explicitlyDisabled
}

public enum AudioSessionRouteChangeReason: UInt, Sendable, Equatable {
    case unknown = 0
    case newDeviceAvailable = 1
    case oldDeviceUnavailable = 2
    case categoryChange = 3
    case override = 4
    case wakeFromSleep = 5
    case noSuitableRouteForCategory = 6
    case routeConfigurationChange = 7
}

public enum AudioSessionInterruptionType: UInt, Sendable, Equatable {
    case began = 1
    case ended = 0
}

public struct AudioSessionInterruptionEndedOptions: OptionSet, Sendable, Equatable {
    public let rawValue: UInt

    public init(rawValue: UInt) {
        self.rawValue = rawValue
    }

    /// Matches `AVAudioSession.InterruptionOptions.shouldResume` (UIKit maps option value 1).
    public static let shouldResume = AudioSessionInterruptionEndedOptions(rawValue: 1 << 0)
}

/// Normalized session events for lab tests (injected) and iOS `NotificationCenter` adapters.
public enum AudioSessionNormalizedEvent: Sendable, Equatable {
    case interruptionBegan
    case interruptionEnded(shouldResume: Bool)
    case routeChanged(reason: AudioSessionRouteChangeReason, previousRoute: AudioOutputRoute?)
    case mediaServicesWereReset
}

public struct ArcReceiveBackgroundAudioResumePolicy: Sendable, Hashable {
    public var resumeAfterInterruptionWhenSystemAllows: Bool
    public var resumeAfterRouteChange: Bool
    public var resumeReceiveAfterWSSReconnect: Bool

    public init(
        resumeAfterInterruptionWhenSystemAllows: Bool = true,
        resumeAfterRouteChange: Bool = true,
        resumeReceiveAfterWSSReconnect: Bool = true
    ) {
        self.resumeAfterInterruptionWhenSystemAllows = resumeAfterInterruptionWhenSystemAllows
        self.resumeAfterRouteChange = resumeAfterRouteChange
        self.resumeReceiveAfterWSSReconnect = resumeReceiveAfterWSSReconnect
    }

    public static let receiveOnlySpike = ArcReceiveBackgroundAudioResumePolicy()
}

public struct ArcReceiveBackgroundAudioTelemetry: Sendable, Equatable {
    public var interruptionCount: Int
    public var routeChangeCount: Int
    public var wssDisconnectCount: Int
    public var resumeCount: Int
    public var rejectedModeRequests: Int

    public init(
        interruptionCount: Int = 0,
        routeChangeCount: Int = 0,
        wssDisconnectCount: Int = 0,
        resumeCount: Int = 0,
        rejectedModeRequests: Int = 0
    ) {
        self.interruptionCount = interruptionCount
        self.routeChangeCount = routeChangeCount
        self.wssDisconnectCount = wssDisconnectCount
        self.resumeCount = resumeCount
        self.rejectedModeRequests = rejectedModeRequests
    }
}