import Foundation
import ArcCommandWatchCompanion

public struct ArcWatchIndependentReadPresentation: Equatable, Sendable {
    public var hubLink: ArcWatchHubLinkPresentation
    public var snapshot: ArcWatchSnapshot?
    public var dataPathLabel: String
    public var phoneUnavailableAssumed: Bool

    public init(
        hubLink: ArcWatchHubLinkPresentation,
        snapshot: ArcWatchSnapshot?,
        dataPathLabel: String = "HTTPS read",
        phoneUnavailableAssumed: Bool = true
    ) {
        self.hubLink = hubLink
        self.snapshot = snapshot
        self.dataPathLabel = dataPathLabel
        self.phoneUnavailableAssumed = phoneUnavailableAssumed
    }
}

public enum ArcWatchIndependentPresentationEngine {
    public static func derive(snapshot: ArcWatchSnapshot?, now: Date) -> ArcWatchIndependentReadPresentation {
        guard let snapshot, !snapshot.sessionCleared else {
            return ArcWatchIndependentReadPresentation(hubLink: .cleared, snapshot: nil)
        }
        let hubLink: ArcWatchHubLinkPresentation = snapshot.connectionPhaseSummary == "active"
            ? .hubActive : .hubOffline
        return ArcWatchIndependentReadPresentation(
            hubLink: hubLink,
            snapshot: snapshot,
            phoneUnavailableAssumed: snapshot.iphoneLink == .disconnected
        )
    }
}