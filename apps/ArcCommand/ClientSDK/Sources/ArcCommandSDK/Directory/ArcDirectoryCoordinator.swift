import Foundation

public enum ArcDirectoryError: Error, Sendable {
    case missingSessionLease
    case missingDirectoryScope
}

/// Sends `directory.subscribe` / `presence.client` over injected signaling (#531).
public final class ArcDirectoryCoordinator: @unchecked Sendable {
    private let signaling: ArcSignalingTransport
    private let leases: LeaseRegistry
    private let sessionBootID: @Sendable () -> String
    private let now: @Sendable () -> Date

    public init(
        signaling: ArcSignalingTransport,
        leases: LeaseRegistry,
        sessionBootID: @escaping @Sendable () -> String,
        now: @escaping @Sendable () -> Date = { Date() }
    ) {
        self.signaling = signaling
        self.leases = leases
        self.sessionBootID = sessionBootID
        self.now = now
    }

    public func subscribe(
        leaseToken: String,
        channelIDs: [String] = [],
        includeOffline: Bool = true
    ) async throws {
        guard leases.validate(token: leaseToken, scope: .directoryRead, now: now()) else {
            throw ArcDirectoryError.missingDirectoryScope
        }
        let emitted = now()
        let sub = DirectorySubscribe(
            kind: DirectorySubscribe.kind,
            header: MessageHeader(
                schemaVersion: ArcCommandConstants.schemaVersion,
                messageID: ArcIDs.newMessageID(),
                emittedAt: emitted,
                bootID: sessionBootID(),
                seq: 0,
                source: MessageSource(module: "arc-cmd-client", version: "0.0.0-sdk")
            ),
            channelIDs: channelIDs,
            includeOffline: includeOffline
        )
        try await signaling.send(try ArcCommandMessageCodec.encode(.directorySubscribe(sub)))
    }

    public func publishMonitorSelection(
        leaseToken: String,
        monitoringChannelIDs: [String],
        foreground: Bool = true
    ) async throws {
        guard leases.validate(token: leaseToken, scope: .monitor, now: now()) else {
            throw ArcDirectoryError.missingSessionLease
        }
        let emitted = now()
        let presence = ClientPresence(
            kind: ClientPresence.kind,
            header: MessageHeader(
                schemaVersion: ArcCommandConstants.schemaVersion,
                messageID: ArcIDs.newMessageID(),
                emittedAt: emitted,
                bootID: sessionBootID(),
                seq: 0,
                source: MessageSource(module: "arc-cmd-client", version: "0.0.0-sdk")
            ),
            foreground: foreground,
            monitoringChannelIDs: monitoringChannelIDs
        )
        try await signaling.send(try ArcCommandMessageCodec.encode(.clientPresence(presence)))
    }
}