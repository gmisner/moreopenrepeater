import Foundation

/// Lab-only Hub that speaks `arc-command-client` over an in-memory WSS stand-in.
public final class MockArcCommandHub: @unchecked Sendable {
    public let link = InMemorySignalingLink()
    public let transport: InMemorySignalingTransport
    public let leases = LeaseRegistry()
    public let txLeases = ActiveTxLeaseRegistry()
    public let replay = ReplayGuard()
    public let idempotency = IdempotencyLedger()

    private let welcomeTemplate: HubWelcome
    private let sessionGrantScopes: Set<LeaseScope>
    private let allowedSites: Set<String>?
    private var channelCatalog: [ChannelRef]
    private var channelStates: [String: ChannelState]
    private var topologyTelemetry: ArcHubTopologyTelemetry?
    private var seq = 0
    public var labHandshakeOmitSessionLeaseGrant = false
    public var labHandshakeInjectLeaseDeniedAfterHello = false
    public var labHandshakeEmitStaleLeaseBeforeCurrent = false
    /// When set, hub waits at the initial lease grant until the gate resumes (lab/tests).
    public var labHandshakeLeaseHoldGate: LabHandshakeLeaseHoldGate?
    private var labDeferredInitialLeaseHelloRequestID: String?
    private var labDeferredInitialLeaseHelloBootID: String?

    public init(
        welcomeTemplate: HubWelcome,
        channelCatalog: [ChannelRef]? = nil,
        initialChannelStates: [String: ChannelState] = [:],
        sessionGrantScopes: Set<LeaseScope> = [.monitor, .directoryRead],
        allowedSites: Set<String>? = ["site_27175", "site_1999"]
    ) {
        self.transport = InMemorySignalingTransport(link: link, role: .hub)
        self.welcomeTemplate = welcomeTemplate
        self.sessionGrantScopes = sessionGrantScopes
        self.allowedSites = allowedSites
        let sites = welcomeTemplate.sites
        let now = welcomeTemplate.header.emittedAt
        self.channelCatalog =
            channelCatalog
            ?? MockDirectoryCatalog.defaultChannels(
                siteIDs: sites,
                hubID: welcomeTemplate.hubID,
                now: now
            )
        self.channelStates = initialChannelStates
        self.topologyTelemetry = MockTopologyCatalog.defaultTelemetry(siteIDs: sites, now: welcomeTemplate.header.emittedAt)
    }

    @discardableResult
    public func runOnce(now: Date) async throws -> Bool {
        let data: Data
        do {
            data = try await transport.receive()
        } catch ArcSessionError.transportTimeout {
            return false
        }
        let message = try ArcCommandMessageCodec.parse(data: data)
        switch message {
        case .clientHello(let hello):
            try await handleHello(hello, now: now)
        case .sessionHeartbeat(let hb):
            _ = leases.heartbeat(token: hb.leaseToken, now: now)
        case .directorySubscribe(let sub):
            try await handleDirectorySubscribe(sub, now: now)
        case .txRequest(let req):
            try await handleTxRequest(req, now: now)
        case .txLeaseRenew(let renew):
            _ = txLeases.renew(grantID: renew.grantID, now: now)
        case .txRelease(let release):
            txLeases.release(grantID: release.grantID)
            seq += 1
            let decision = TxDecision(
                kind: TxDecision.kind,
                header: MessageHeader(
                    schemaVersion: ArcCommandConstants.schemaVersion,
                    messageID: "txdec\(String(format: "%04d", seq))",
                    emittedAt: now,
                    bootID: welcomeTemplate.header.bootID,
                    seq: seq,
                    source: MessageSource(module: "arc-cmd-hub", version: "0.0.0-mock"),
                    requestID: release.header.messageID
                ),
                status: .released,
                grantID: release.grantID,
                txLeaseExpiresAt: nil,
                txLeaseRenewalSeconds: nil,
                error: nil
            )
            try await transport.send(ArcCommandMessageCodec.encode(.txDecision(decision)))
        default:
            break
        }
        return true
    }

    /// Drains at most one client→hub message when already queued (no blocking wait).
    @discardableResult
    public func runOnceIfPending(now: Date) async throws -> Bool {
        guard let data = await transport.receiveNonblocking() else {
            return false
        }
        let message = try ArcCommandMessageCodec.parse(data: data)
        switch message {
        case .clientHello(let hello):
            try await handleHello(hello, now: now)
        case .sessionHeartbeat(let hb):
            _ = leases.heartbeat(token: hb.leaseToken, now: now)
        case .directorySubscribe(let sub):
            try await handleDirectorySubscribe(sub, now: now)
        case .txRequest(let req):
            try await handleTxRequest(req, now: now)
        case .txLeaseRenew(let renew):
            _ = txLeases.renew(grantID: renew.grantID, now: now)
        case .txRelease(let release):
            txLeases.release(grantID: release.grantID)
            seq += 1
            let decision = TxDecision(
                kind: TxDecision.kind,
                header: MessageHeader(
                    schemaVersion: ArcCommandConstants.schemaVersion,
                    messageID: "txdec\(String(format: "%04d", seq))",
                    emittedAt: now,
                    bootID: welcomeTemplate.header.bootID,
                    seq: seq,
                    source: MessageSource(module: "arc-cmd-hub", version: "0.0.0-mock"),
                    requestID: release.header.messageID
                ),
                status: .released,
                grantID: release.grantID,
                txLeaseExpiresAt: nil,
                txLeaseRenewalSeconds: nil,
                error: nil
            )
            try await transport.send(ArcCommandMessageCodec.encode(.txDecision(decision)))
        default:
            break
        }
        return true
    }

    private func handleHello(_ hello: ClientHello, now: Date) async throws {
        guard hello.selectedHubID == welcomeTemplate.hubID else {
            return
        }
        guard ArcCommandPolicy.isProtocolCompatible(client: hello.protocolVersion, hub: welcomeTemplate.protocolVersion) else {
            return
        }
        seq += 1
        var welcome = welcomeTemplate
        welcome.header.messageID = "hubmsg\(String(format: "%04d", seq))"
        welcome.header.emittedAt = now
        welcome.header.seq = seq
        welcome.header.requestID = hello.header.messageID
        try await transport.send(ArcCommandMessageCodec.encode(.hubWelcome(welcome)))

        if labHandshakeEmitStaleLeaseBeforeCurrent {
            try await labSendSessionLeaseGrant(
                requestID: "stale-previous-hello-request",
                helloBootID: welcome.header.bootID,
                now: now
            )
        }
        if labHandshakeInjectLeaseDeniedAfterHello {
            try await labSendSessionLeaseDenied(requestID: hello.header.messageID, now: now)
            return
        }
        if !labHandshakeOmitSessionLeaseGrant {
            if let labHandshakeLeaseHoldGate {
                labDeferredInitialLeaseHelloRequestID = hello.header.messageID
                labDeferredInitialLeaseHelloBootID = welcome.header.bootID
                await labHandshakeLeaseHoldGate.signalHoldPointReached()
                return
            }
            try await sendInitialSessionLeaseGrant(
                requestID: hello.header.messageID,
                helloBootID: welcome.header.bootID,
                now: now
            )
        }
    }

    /// Delivers a deferred initial lease after `LabHandshakeLeaseHoldGate.resume()`.
    public func labDeliverDeferredInitialSessionLeaseGrant(now: Date) async throws {
        guard let requestID = labDeferredInitialLeaseHelloRequestID,
              let bootID = labDeferredInitialLeaseHelloBootID
        else {
            return
        }
        labDeferredInitialLeaseHelloRequestID = nil
        labDeferredInitialLeaseHelloBootID = nil
        try await sendInitialSessionLeaseGrant(requestID: requestID, helloBootID: bootID, now: now)
    }

    private func sendInitialSessionLeaseGrant(requestID: String, helloBootID: String, now: Date) async throws {
        seq += 1
        let grant = SessionLeaseGrant(
            kind: SessionLeaseGrant.kind,
            header: MessageHeader(
                schemaVersion: ArcCommandConstants.schemaVersion,
                messageID: "lease\(String(format: "%04d", seq))",
                emittedAt: now,
                bootID: helloBootID,
                seq: seq,
                source: MessageSource(module: "arc-cmd-hub", version: "0.0.0-mock"),
                requestID: requestID
            ),
            leaseToken: "lease_token_abc123def456ghi789",
            expiresAt: now.addingTimeInterval(ArcCommandConstants.sessionLeaseWallSeconds),
            scopes: Array(sessionGrantScopes),
            renewable: true,
            heartbeatIntervalSeconds: welcomeTemplate.heartbeatIntervalSeconds,
            sessionLeaseWallSeconds: welcomeTemplate.sessionLeaseWallSeconds
        )
        leases.grant(
            token: grant.leaseToken,
            expiresAt: grant.expiresAt,
            scopes: Set(grant.scopes),
            now: now
        )
        try await transport.send(ArcCommandMessageCodec.encode(.sessionLeaseGrant(grant)))
    }

    public func labSendSessionLeaseGrant(
        requestID: String,
        helloBootID: String,
        now: Date
    ) async throws {
        seq += 1
        let grant = SessionLeaseGrant(
            kind: SessionLeaseGrant.kind,
            header: MessageHeader(
                schemaVersion: ArcCommandConstants.schemaVersion,
                messageID: "lease\(String(format: "%04d", seq))",
                emittedAt: now,
                bootID: helloBootID,
                seq: seq,
                source: MessageSource(module: "arc-cmd-hub", version: "0.0.0-mock"),
                requestID: requestID
            ),
            leaseToken: "lease_token_stale_\(String(format: "%04d", seq))",
            expiresAt: now.addingTimeInterval(ArcCommandConstants.sessionLeaseWallSeconds),
            scopes: Array(sessionGrantScopes),
            renewable: true,
            heartbeatIntervalSeconds: welcomeTemplate.heartbeatIntervalSeconds,
            sessionLeaseWallSeconds: welcomeTemplate.sessionLeaseWallSeconds
        )
        leases.grant(
            token: grant.leaseToken,
            expiresAt: grant.expiresAt,
            scopes: Set(grant.scopes),
            now: now
        )
        try await transport.send(ArcCommandMessageCodec.encode(.sessionLeaseGrant(grant)))
    }

    public func labSendSessionLeaseDenied(requestID: String, now: Date) async throws {
        seq += 1
        let denied = SessionLeaseDenied(
            kind: SessionLeaseDenied.kind,
            header: MessageHeader(
                schemaVersion: ArcCommandConstants.schemaVersion,
                messageID: "leasedenied\(String(format: "%04d", seq))",
                emittedAt: now,
                bootID: welcomeTemplate.header.bootID,
                seq: seq,
                source: MessageSource(module: "arc-cmd-hub", version: "0.0.0-mock"),
                requestID: requestID
            ),
            error: StructuredError(code: "lease.denied", message: "Session lease denied (lab).", retryable: false)
        )
        try await transport.send(ArcCommandMessageCodec.encode(.sessionLeaseDenied(denied)))
    }

    private func handleDirectorySubscribe(_ sub: DirectorySubscribe, now: Date) async throws {
        guard sessionGrantScopes.contains(.directoryRead) else { return }
        let scoped = MockDirectoryCatalog.applyScope(
            channels: channelCatalog,
            allowedSites: allowedSites
        )
        var visible = MockDirectoryCatalog.filterVisible(
            channels: scoped,
            allowedSites: allowedSites
        )
        if !sub.includeOffline {
            visible = visible.filter { channelStates[$0.channelID] ?? $0.state != .offline }
        }
        if !sub.channelIDs.isEmpty {
            let filter = Set(sub.channelIDs)
            visible = visible.filter { filter.contains($0.channelID) }
        }
        let rows = visible.map { ref -> ChannelRef in
            var next = ref
            if let forced = channelStates[ref.channelID] {
                next.state = forced
            }
            next.lastSeenAt = channelStateLastSeen(for: next, now: now)
            return next
        }
        seq += 1
        let snap = DirectorySnapshot(
            kind: DirectorySnapshot.kind,
            header: MessageHeader(
                schemaVersion: ArcCommandConstants.schemaVersion,
                messageID: "dir\(String(format: "%04d", seq))",
                emittedAt: now,
                bootID: welcomeTemplate.header.bootID,
                seq: seq,
                source: MessageSource(module: "arc-cmd-hub", version: "0.0.0-mock"),
                requestID: sub.header.messageID
            ),
            channels: rows,
            generatedAt: now,
            freshnessPolicy: welcomeTemplate.freshnessPolicy
        )
        try await transport.send(ArcCommandMessageCodec.encode(.directorySnapshot(snap)))
    }

    private func channelStateLastSeen(for ref: ChannelRef, now: Date) -> Date? {
        let state = channelStates[ref.channelID] ?? ref.state
        switch state {
        case .online, .degraded:
            return now
        case .stale:
            return now.addingTimeInterval(-welcomeTemplate.freshnessPolicy.staleAfterSeconds - 1)
        case .offline:
            return now.addingTimeInterval(-welcomeTemplate.freshnessPolicy.offlineAfterSeconds - 1)
        case .unknown:
            return nil
        }
    }

    private func handleTxRequest(_ req: TxRequest, now: Date) async throws {
        if let allowedSites, !allowedSites.contains(siteID(from: req.channelID)) {
            seq += 1
            let decision = TxDecision(
                kind: TxDecision.kind,
                header: MessageHeader(
                    schemaVersion: ArcCommandConstants.schemaVersion,
                    messageID: "txdec\(String(format: "%04d", seq))",
                    emittedAt: now,
                    bootID: welcomeTemplate.header.bootID,
                    seq: seq,
                    source: MessageSource(module: "arc-cmd-hub", version: "0.0.0-mock"),
                    requestID: req.header.messageID
                ),
                status: .denied,
                grantID: nil,
                txLeaseExpiresAt: nil,
                txLeaseRenewalSeconds: nil,
                error: StructuredError(
                    code: "auth.site_scope_denied",
                    message: "Operator lacks PTT scope for this site/channel.",
                    retryable: false
                )
            )
            try await transport.send(ArcCommandMessageCodec.encode(.txDecision(decision)))
            return
        }
        let channelState = channelStates[req.channelID] ?? .unknown
        let (status, err) = TxScreening.screenTxRequest(
            req,
            now: now,
            ledger: idempotency,
            replay: replay,
            leases: leases,
            channelState: channelState
        )
        seq += 1
        var decision = TxDecision(
            kind: TxDecision.kind,
            header: MessageHeader(
                schemaVersion: ArcCommandConstants.schemaVersion,
                messageID: "txdec\(String(format: "%04d", seq))",
                emittedAt: now,
                bootID: welcomeTemplate.header.bootID,
                seq: seq,
                source: MessageSource(module: "arc-cmd-hub", version: "0.0.0-mock"),
                requestID: req.header.messageID
            ),
            status: status,
            grantID: nil,
            txLeaseExpiresAt: nil,
            txLeaseRenewalSeconds: nil,
            error: err
        )
        if status == .granted {
            let grantID = "grant\(String(format: "%04d", seq))"
            let expires = txLeases.issue(grantID: grantID, now: now)
            decision.grantID = grantID
            decision.txLeaseExpiresAt = expires
            decision.txLeaseRenewalSeconds = welcomeTemplate.txLeaseRenewalSeconds
        }
        try await transport.send(ArcCommandMessageCodec.encode(.txDecision(decision)))
    }

    private func siteID(from channelID: String) -> String {
        if let dot = channelID.firstIndex(of: ".") {
            return String(channelID[..<dot])
        }
        return channelID
    }

    public func setChannelState(_ channelID: String, _ state: ChannelState) {
        channelStates[channelID] = state
    }

    public func updateCatalog(_ channels: [ChannelRef]) {
        channelCatalog = channels
    }

    public func revokeSession() {
        leases.revokeAll()
    }

    public func hubTopologyTelemetry(now: Date) -> ArcHubTopologyTelemetry? {
        topologyTelemetry
    }

    public func setTopologyTelemetry(_ telemetry: ArcHubTopologyTelemetry?) {
        topologyTelemetry = telemetry
    }

    /// Push `presence.sites` to the client transport (lab telemetry pump).
    public func emitSitePresence(rows: [SitePresenceRow], now: Date) async throws {
        seq += 1
        let batch = SitePresenceBatch(
            kind: SitePresenceBatch.kind,
            header: MessageHeader(
                schemaVersion: ArcCommandConstants.schemaVersion,
                messageID: "pres\(String(format: "%04d", seq))",
                emittedAt: now,
                bootID: welcomeTemplate.header.bootID,
                seq: seq,
                source: MessageSource(module: "arc-cmd-hub", version: "0.0.0-mock")
            ),
            rows: rows
        )
        try await transport.send(ArcCommandMessageCodec.encode(.sitePresenceBatch(batch)))
    }
}