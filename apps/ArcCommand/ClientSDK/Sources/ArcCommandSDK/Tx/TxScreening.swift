import Foundation

public enum TxScreening {
    public static func screenTxRequest(
        _ request: TxRequest,
        now: Date,
        ledger: IdempotencyLedger,
        replay: ReplayGuard,
        leases: LeaseRegistry,
        channelState: ChannelState = .unknown
    ) -> (TxStatus, StructuredError?) {
        if !replay.checkAndRecord(key: request.wireNonce, now: now) {
            return (
                .denied,
                StructuredError(
                    code: "tx.replay_rejected",
                    message: "wire_nonce was already used.",
                    retryable: false
                )
            )
        }
        if request.isExpired(at: now) {
            return (
                .expired,
                StructuredError(
                    code: "tx.expired",
                    message: "The TX deadline passed before the hub could act."
                )
            )
        }
        if !ArcCommandPolicy.channelAllowsTxGrant(channelState) {
            let code: String
            switch channelState {
            case .offline: code = "tx.destination_offline"
            case .unknown: code = "tx.destination_unknown"
            default: code = "tx.destination_stale"
            }
            let retryable = channelState == .stale || channelState == .unknown
            return (
                .denied,
                StructuredError(
                    code: code,
                    message: "Destination is unknown, stale, or offline; new TX grants are not issued.",
                    retryable: retryable,
                    retryAfterSeconds: retryable ? ArcCommandConstants.defaultStaleAfterSeconds : nil
                )
            )
        }
        if !leases.validate(token: request.leaseToken, scope: .pttRequest, now: now) {
            return (
                .denied,
                StructuredError(
                    code: "lease.invalid",
                    message: "Lease is missing, expired, or lacks ptt.request scope.",
                    retryable: true,
                    retryAfterSeconds: 5
                )
            )
        }
        if !ledger.record(key: request.idempotencyKey, deadline: request.deadline, now: now) {
            return (.duplicate, nil)
        }
        return (.granted, nil)
    }
}