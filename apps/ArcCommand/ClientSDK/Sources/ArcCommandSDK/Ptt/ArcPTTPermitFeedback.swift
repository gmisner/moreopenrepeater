import Foundation

/// Protocol-based permit tone / haptic hooks; no-ops in tests (#530).
public protocol ArcPTTPermitFeedback: Sendable {
    func permitRequesting() async
    func permitGranted() async
    func permitDenied(code: String) async
    func permitBusy() async
    func permitReleased() async
    func permitLeaseExpired() async
}

public struct ArcNoOpPTTPermitFeedback: ArcPTTPermitFeedback {
    public init() {}
    public func permitRequesting() async {}
    public func permitGranted() async {}
    public func permitDenied(code: String) async {}
    public func permitBusy() async {}
    public func permitReleased() async {}
    public func permitLeaseExpired() async {}
}