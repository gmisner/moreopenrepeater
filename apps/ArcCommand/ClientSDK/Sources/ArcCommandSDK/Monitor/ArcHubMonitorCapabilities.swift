import Foundation

/// Parsed `hub.welcome` capability strings for monitor/scan (#532 / ARC-M11). Lab flags only — no new wire kinds.
public struct ArcHubMonitorCapabilities: Sendable, Hashable {
    public var multiMonitor: Bool
    public var mixedMultiStream: Bool
    public var splitStereo: Bool
    public var maxConcurrentAudioChannels: Int

    public init(
        multiMonitor: Bool = false,
        mixedMultiStream: Bool = false,
        splitStereo: Bool = false,
        maxConcurrentAudioChannels: Int = 1
    ) {
        self.multiMonitor = multiMonitor
        self.mixedMultiStream = mixedMultiStream
        self.splitStereo = splitStereo
        self.maxConcurrentAudioChannels = max(1, maxConcurrentAudioChannels)
    }

    public static let labDefault = ArcHubMonitorCapabilities(
        multiMonitor: true,
        mixedMultiStream: false,
        splitStereo: false,
        maxConcurrentAudioChannels: 4
    )

    public static func parse(
        _ capabilities: [String],
        defaultMaxConcurrent: Int = 4
    ) -> ArcHubMonitorCapabilities {
        let normalized = Set(capabilities.map { $0.trimmingCharacters(in: .whitespacesAndNewlines).lowercased() })
        let multi = normalized.contains("multi.monitor")
        if !multi {
            return ArcHubMonitorCapabilities(multiMonitor: false, maxConcurrentAudioChannels: 1)
        }
        var maxConcurrent = defaultMaxConcurrent
        for cap in normalized where cap.hasPrefix("multi.monitor.limit.") {
            let suffix = cap.replacingOccurrences(of: "multi.monitor.limit.", with: "")
            if let parsed = Int(suffix), parsed >= 1 {
                maxConcurrent = parsed
            }
        }
        return ArcHubMonitorCapabilities(
            multiMonitor: true,
            mixedMultiStream: normalized.contains("multi.monitor.mix"),
            splitStereo: normalized.contains("multi.monitor.stereo"),
            maxConcurrentAudioChannels: maxConcurrent
        )
    }
}