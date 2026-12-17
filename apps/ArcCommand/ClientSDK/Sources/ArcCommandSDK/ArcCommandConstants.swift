import Foundation

public enum ArcCommandConstants {
    public static let schemaVersion = 1
    public static let protocolMajor = 0
    public static let protocolMinor = 1

    public static let sessionLeaseWallSeconds: TimeInterval = 300
    public static let heartbeatIntervalSeconds: TimeInterval = 2
    public static let heartbeatMissLimit = 2
    /// Wall-clock budget for signaling welcome + initial session lease after `client.hello`.
    public static let signalingHandshakeTimeoutSeconds: TimeInterval = 30

    /// Core-enforced TX lease TTL on issue and each valid renew.
    public static let activeTxLeaseTTLSeconds: TimeInterval = 1.0
    /// Client send cadence for `tx.lease.renew` only (not TTL).
    public static let activeTxLeaseRenewalCadenceSeconds: TimeInterval = 0.25
    /// Lab/mock: send-to-acceptance age (receipt − header `emittedAt`) above this rejects renew (ADR 0018).
    public static let txLeaseRenewSenderFreshnessSeconds: TimeInterval = 0.05

    public static let defaultStaleAfterSeconds: TimeInterval = 5
    public static let defaultOfflineAfterSeconds: TimeInterval = 15

    public static var clientProtocolVersion: ProtocolVersion {
        ProtocolVersion(major: protocolMajor, minor: protocolMinor)
    }
}