import Foundation

public enum ArcSignalingTransportError: Error, Sendable, Equatable {
    case clearWebSocketNotOptIn
    case clearWebSocketNotLoopback
    case signalingOriginMismatch
    case signalingSchemeRejected
    case redirectURINotApproved
    case tlsPinningRequired
    case tlsVerificationFailed
    case notConnected
    case readerStopped(connectionGeneration: UInt64)
    case signalingReceiveSuperseded(connectionGeneration: UInt64)
}