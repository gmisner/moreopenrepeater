import Foundation

/// Simple layout hooks for portrait, landscape, and split view (#528).
public struct ArcDispatchLayoutConfiguration: Sendable, Equatable {
    public var sidebarWidth: Double
    public var channelColumnMinimumWidth: Double
    public var showsActivityTimeline: Bool
    public var txPanelPinned: Bool

    public init(
        sidebarWidth: Double = 280,
        channelColumnMinimumWidth: Double = 320,
        showsActivityTimeline: Bool = true,
        txPanelPinned: Bool = true
    ) {
        self.sidebarWidth = sidebarWidth
        self.channelColumnMinimumWidth = channelColumnMinimumWidth
        self.showsActivityTimeline = showsActivityTimeline
        self.txPanelPinned = txPanelPinned
    }

    public static let `default` = ArcDispatchLayoutConfiguration()

    public func adapted(for horizontalSizeClass: ArcDispatchHorizontalSizeClass) -> ArcDispatchLayoutConfiguration {
        switch horizontalSizeClass {
        case .compact:
            ArcDispatchLayoutConfiguration(
                sidebarWidth: 0,
                channelColumnMinimumWidth: 280,
                showsActivityTimeline: showsActivityTimeline,
                txPanelPinned: txPanelPinned
            )
        case .regular:
            self
        }
    }
}

public enum ArcDispatchHorizontalSizeClass: Sendable {
    case compact
    case regular
}