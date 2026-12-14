import Foundation

/// Lab/CI: payload is little-endian PCM16 at `MediaProfile.sampleRateHz` (ADR 0018 diagnostic path).
public struct DiagnosticPCMDecoder: ArcMediaDecoder {
    public init() {}

    public func decode(_ frame: EncodedMediaFrame, profile: MediaProfile) throws -> PCMFrame {
        let byteCount = frame.payload.count
        guard byteCount.isMultiple(of: 2) else {
            throw ReceiveAudioError.decodeFailed
        }
        var samples = [Int16]()
        samples.reserveCapacity(byteCount / 2)
        frame.payload.withUnsafeBytes { raw in
            let buffer = raw.bindMemory(to: UInt16.self)
            for index in 0..<buffer.count {
                samples.append(Int16(bitPattern: buffer[index]))
            }
        }
        return PCMFrame(samples: samples, sampleRateHz: profile.sampleRateHz, sequence: frame.sequence)
    }
}

/// Fixture path standing in for Opus until Pi-gated WebRTC decoder lands (#529).
public struct FixtureOpusMediaDecoder: ArcMediaDecoder {
    public var inner: DiagnosticPCMDecoder

    public init(inner: DiagnosticPCMDecoder = DiagnosticPCMDecoder()) {
        self.inner = inner
    }

    public func decode(_ frame: EncodedMediaFrame, profile: MediaProfile) throws -> PCMFrame {
        try inner.decode(frame, profile: profile)
    }
}

public struct SilenceLossConcealment: LossConcealmentStrategy {
    public var samplesPerFrame: Int

    public init(samplesPerFrame: Int = 320) {
        self.samplesPerFrame = samplesPerFrame
    }

    public func concealedPayload(missingSequence: UInt32, profile: MediaProfile) -> Data? {
        let sampleCount = max(1, samplesPerFrame)
        let data = Data(count: sampleCount * 2)
        _ = missingSequence
        _ = profile
        return data
    }
}