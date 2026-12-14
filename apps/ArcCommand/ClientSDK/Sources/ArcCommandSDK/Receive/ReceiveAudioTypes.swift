import Foundation

/// Opus RTP timestamp clock (ADR 0018). Distinct from `MediaProfile.sampleRateHz` processing hints.
public enum ReceiveMediaClock {
    public static let opusRtpClockHz = 48_000
}

public struct EncodedMediaFrame: Sendable, Hashable {
    public var sequence: UInt32
    /// RTP-style timestamp ticks at `ReceiveMediaClock.opusRtpClockHz` when codec is Opus.
    public var rtpTimestamp: UInt32
    public var payload: Data
    public var receivedAtMonotonic: TimeInterval

    public init(
        sequence: UInt32,
        rtpTimestamp: UInt32,
        payload: Data,
        receivedAtMonotonic: TimeInterval
    ) {
        self.sequence = sequence
        self.rtpTimestamp = rtpTimestamp
        self.payload = payload
        self.receivedAtMonotonic = receivedAtMonotonic
    }
}

public struct PCMFrame: Sendable, Hashable {
    public var samples: [Int16]
    public var sampleRateHz: Int
    public var sequence: UInt32

    public init(samples: [Int16], sampleRateHz: Int, sequence: UInt32) {
        self.samples = samples
        self.sampleRateHz = sampleRateHz
        self.sequence = sequence
    }
}

public struct ReceiveAudioConfiguration: Sendable, Hashable {
    public var targetJitterMs: Int
    public var maxJitterFrames: Int
    public var maxIngressQueueFrames: Int
    public var frameDurationMs: Int
    public var gain: Float
    public var isMuted: Bool

    public init(
        targetJitterMs: Int = 60,
        maxJitterFrames: Int = 32,
        maxIngressQueueFrames: Int = 64,
        frameDurationMs: Int = 20,
        gain: Float = 1.0,
        isMuted: Bool = false
    ) {
        precondition(targetJitterMs >= 0)
        precondition(maxJitterFrames > 0)
        precondition(maxIngressQueueFrames > 0)
        precondition(frameDurationMs > 0)
        self.targetJitterMs = targetJitterMs
        self.maxJitterFrames = maxJitterFrames
        self.maxIngressQueueFrames = maxIngressQueueFrames
        self.frameDurationMs = frameDurationMs
        self.gain = gain
        self.isMuted = isMuted
    }
}

public struct ReceiveAudioStats: Sendable, Hashable {
    public var ingressDropped: Int
    public var jitterDropped: Int
    public var concealedFrames: Int
    public var decodedFrames: Int
    public var outputFrames: Int
    public var interruptionCount: Int

    public init(
        ingressDropped: Int = 0,
        jitterDropped: Int = 0,
        concealedFrames: Int = 0,
        decodedFrames: Int = 0,
        outputFrames: Int = 0,
        interruptionCount: Int = 0
    ) {
        self.ingressDropped = ingressDropped
        self.jitterDropped = jitterDropped
        self.concealedFrames = concealedFrames
        self.decodedFrames = decodedFrames
        self.outputFrames = outputFrames
        self.interruptionCount = interruptionCount
    }
}

public enum ReceiveAudioInterruptionKind: Sendable, Hashable {
    case systemAudio
    case routeChange
    case sessionSuspended
}

/// Production adapters must bind ICE/SDP/media ingress to the authenticated WSS session (ADR 0018).
public struct ReceiveMediaSessionBinding: Sendable, Hashable {
    public var wssSessionBinding: String
    public var profile: MediaProfile

    public init(wssSessionBinding: String, profile: MediaProfile) {
        self.wssSessionBinding = wssSessionBinding
        self.profile = profile
    }
}