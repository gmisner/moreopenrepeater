#if os(iOS)
import AVFoundation
import Foundation

/// Draft device playback seam (#529). Lab/CI uses `MockAudioOutputSink`; no AVAudioEngine start here.
@MainActor
public final class AVAudioReceiveOutputSink: AudioOutputSink, @unchecked Sendable {
    public init() {}

    public func submit(_ frame: PCMFrame) async {
        _ = frame
    }

    public func flush() async {}

    public func reset() async {}
}
#endif