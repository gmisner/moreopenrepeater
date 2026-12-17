import Foundation

/// In-process lab confirmation of an accepted `tx.lease.renew` (#530).
/// Not v0.1 wire — production `tx.lease.ack` remains deferred.
public struct ArcLabLeaseRenewalConfirmation: Sendable, Equatable {
    public var requestMessageID: String
    public var grantID: String
    public var leaseToken: String
    public var acceptedAt: Date
    public var txLeaseExpiresAt: Date

    public init(
        requestMessageID: String,
        grantID: String,
        leaseToken: String,
        acceptedAt: Date,
        txLeaseExpiresAt: Date
    ) {
        self.requestMessageID = requestMessageID
        self.grantID = grantID
        self.leaseToken = leaseToken
        self.acceptedAt = acceptedAt
        self.txLeaseExpiresAt = txLeaseExpiresAt
    }
}

/// Typed mock Hub → coordinator seam for lab renew acceptance only.
public protocol ArcLabLeaseRenewalConfirming: AnyObject, Sendable {
    func confirmLabLeaseRenewal(_ confirmation: ArcLabLeaseRenewalConfirmation) async
}