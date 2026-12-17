import Foundation

/// Lab-only Hub that speaks `arc-command-client` over an in-memory WSS stand-in.
public final class MockArcCommandHub: @unchecked Sendable {
    public let link = InMemorySignalingLink()
    public let transport: InMemorySignalingTransport
    public let leases = LeaseRegistry()
    public let txLeases = ActiveTxLeaseRegistry()
    public let replay = ReplayGuard()
    public let idempotency = IdempotencyLedger()
    public let coreArbiter: SimulatedCorePTTArbiter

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
    private let instanceID = UUID().uuidString.replacingOccurrences(of: "-", with: "").prefix(8)
    public private(set) var renewConfirmationsSent = 0
    public weak var labLeaseRenewalConfirming: ArcLabLeaseRenewalConfirming?

    public func coreArbiterActiveGrantID(now: Date) -> String? {
        coreArbiter.activeGrantSnapshot(now: now)?.grantID
    }
    private let renewReplay = ReplayGuard()
    private var lastRenewSeqBySession: [String: Int] = [:]
    private var activeGrantChannelID: String?
    private var lastTxGrantAt: Date?
    private var establishedTransmitReadiness: Set<String> = []
    public var labHandshakeLeaseHoldGate: LabHandshakeLeaseHoldGate?
    private var labDeferredInitialLeaseHelloRequestID: String?
    private var labDeferredInitialLeaseHelloBootID: String?

    public init(
        welcomeTemplate: HubWelcome,
        channelCatalog: [ChannelRef]? = nil,
        initialChannelStates: [String: ChannelState] = [:],
        sessionGrantScopes: Set<LeaseScope> = [.monitor, .directoryRead],
        allowedSites: Set<String>? = ["site_27175", "site_1999"],
        coreArbiter: SimulatedCorePTTArbiter? = nil
    ) {
        self.transport = InMemorySignalingTransport(link: link, role: .hub)
        self.coreArbiter = coreArbiter ?? SimulatedCorePTTArbiter(idempotency: IdempotencyLedger(), replay: ReplayGuard())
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
            try await handleTxLeaseRenew(renew, now: now)
        case .txRelease(let release):
            try await handleTxRelease(release, now: now)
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
            try await handleTxLeaseRenew(renew, now: now)
        case .txRelease(let release):
            try await handleTxRelease(release, now: now)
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
            let sessionKey = hubGrantSessionKey(leaseToken: req.leaseToken)
            switch coreArbiter.submitRequest(
                hubGrantSessionKey: sessionKey,
                channelID: req.channelID,
                idempotencyKey: req.idempotencyKey,
                wireNonce: req.wireNonce,
                deadline: req.deadline,
                seq: req.header.seq,
                now: now
            ) {
            case .granted(let coreGrant):
                activeGrantChannelID = coreGrant.channelID
                lastTxGrantAt = now
                if channelState == .online {
                    establishedTransmitReadiness.insert(coreGrant.channelID)
                }
                _ = txLeases.adopt(grantID: coreGrant.grantID, expiresAt: coreGrant.expiresAt)
                decision.grantID = coreGrant.grantID
                decision.txLeaseExpiresAt = coreGrant.expiresAt
                decision.txLeaseRenewalSeconds = welcomeTemplate.txLeaseRenewalSeconds
            case .duplicate:
                decision.status = .duplicate
                decision.error = nil
            case .expired:
                decision.status = .expired
                decision.error = StructuredError(
                    code: "tx.expired",
                    message: "The TX deadline passed before the core could act."
                )
            case .denied(let code, let message, let retryable):
                decision.status = .denied
                decision.error = StructuredError(
                    code: code,
                    message: message,
                    retryable: retryable
                )
            }
        } else if status == .duplicate {
            // Screening duplicate — arbiter not consulted.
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

    /// Lab: simulate eligibility lost for renew without clearing the active core grant.
    public func labClearEstablishedTransmitReadiness(channelID: String) {
        establishedTransmitReadiness.remove(channelID)
    }

    public func updateCatalog(_ channels: [ChannelRef]) {
        channelCatalog = channels
    }

    /// Revokes operator session lease(s). When `leaseToken` is set, revokes only that token and any core TX grant bound to its Hub session epoch.
    public func revokeSession(leaseToken: String? = nil, now: Date = Date()) {
        if let leaseToken {
            leases.revoke(token: leaseToken)
            let sessionKey = hubGrantSessionKey(leaseToken: leaseToken)
            if let active = coreArbiter.activeGrantSnapshot(now: now),
               active.hubGrantSessionKey == sessionKey
            {
                _ = coreArbiter.revokeGrant(grantID: active.grantID, now: now)
                txLeases.release(grantID: active.grantID)
                activeGrantChannelID = nil
            }
        } else {
            leases.revokeAll()
            if let active = coreArbiter.activeGrantSnapshot(now: now) {
                _ = coreArbiter.revokeGrant(grantID: active.grantID, now: now)
                txLeases.release(grantID: active.grantID)
            }
            activeGrantChannelID = nil
        }
    }

    private func hubGrantSessionKey(leaseToken: String) -> String {
        "\(leaseToken):\(welcomeTemplate.sessionAffinityID):\(instanceID)"
    }

    private func handleTxLeaseRenew(_ renew: TxLeaseRenew, now: Date) async throws {
        guard leases.validate(token: renew.leaseToken, scope: .pttRequest, now: now) else { return }
        guard let channelID = activeGrantChannelID else { return }
        guard channelCatalog.contains(where: { $0.channelID == channelID }) else { return }
        let catalogState = channelCatalog.first { $0.channelID == channelID }?.state
        let channelState = channelStates[channelID] ?? catalogState ?? .unknown
        if channelState == .unknown || channelState == .offline || channelState == .stale {
            return
        }
        let senderAge = now.timeIntervalSince(renew.header.emittedAt)
        if senderAge < 0 || senderAge > ArcCommandConstants.txLeaseRenewSenderFreshnessSeconds {
            return
        }
        let sessionKey = hubGrantSessionKey(leaseToken: renew.leaseToken)
        if let lastSeq = lastRenewSeqBySession[sessionKey], renew.header.seq <= lastSeq {
            return
        }
        let replayKey = "renew:\(sessionKey):\(renew.wireNonce)"
        guard renewReplay.checkAndRecord(key: replayKey, now: now) else { return }
        lastRenewSeqBySession[sessionKey] = renew.header.seq
        if channelState == .degraded, !establishedTransmitReadiness.contains(channelID) {
            return
        }
        if destinationEligibility(channelID: channelID) != nil {
            return
        }
        let acceptedAt = now
        guard let newExpiry = coreArbiter.renew(
            grantID: renew.grantID,
            hubGrantSessionKey: sessionKey,
            acceptedAt: acceptedAt
        ) else {
            return
        }
        _ = txLeases.adopt(grantID: renew.grantID, expiresAt: newExpiry)
        let confirmation = ArcLabLeaseRenewalConfirmation(
            requestMessageID: renew.header.messageID,
            grantID: renew.grantID,
            leaseToken: renew.leaseToken,
            acceptedAt: acceptedAt,
            txLeaseExpiresAt: newExpiry
        )
        renewConfirmationsSent += 1
        await labLeaseRenewalConfirming?.confirmLabLeaseRenewal(confirmation)
    }

    private func destinationEligibility(channelID: String) -> ArcDirectorySelectionFailure? {
        let scopedChannel = channelCatalog.first { $0.channelID == channelID }
        let state = channelStates[channelID] ?? scopedChannel?.state ?? .unknown
        if state == .offline { return .destinationOffline }
        if state == .stale { return .destinationStale }
        return nil
    }

    private func handleTxRelease(_ release: TxRelease, now: Date) async throws {
        let sessionKey = hubGrantSessionKey(leaseToken: release.leaseToken)
        let outcome = coreArbiter.release(grantID: release.grantID, hubGrantSessionKey: sessionKey)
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
                requestID: release.header.messageID
            ),
            status: .released,
            grantID: release.grantID,
            txLeaseExpiresAt: nil,
            txLeaseRenewalSeconds: nil,
            error: nil
        )
        switch outcome {
        case .released:
            txLeases.release(grantID: release.grantID)
            activeGrantChannelID = nil
        case .notActive, .grantMismatch:
            decision.status = .denied
            decision.error = StructuredError(
                code: "tx.release_not_active",
                message: "No active grant matched the release.",
                retryable: false
            )
        case .sessionMismatch:
            decision.status = .denied
            decision.error = StructuredError(
                code: "lease.invalid",
                message: "Release session did not match the active grant.",
                retryable: false
            )
        }
        try await transport.send(ArcCommandMessageCodec.encode(.txDecision(decision)))
    }

    /// Emit `tx.decision` `revoked` for the active core grant (lab fault injection).
    public func revokeActiveTransmitGrant(now: Date) async throws {
        guard let active = coreArbiter.activeGrantSnapshot(now: now),
              let grant = coreArbiter.revokeGrant(grantID: active.grantID, now: now)
        else { return }
        txLeases.release(grantID: grant.grantID)
        activeGrantChannelID = nil
        seq += 1
        let decision = TxDecision(
            kind: TxDecision.kind,
            header: MessageHeader(
                schemaVersion: ArcCommandConstants.schemaVersion,
                messageID: "txdec\(String(format: "%04d", seq))",
                emittedAt: now,
                bootID: welcomeTemplate.header.bootID,
                seq: seq,
                source: MessageSource(module: "arc-cmd-hub", version: "0.0.0-mock")
            ),
            status: .revoked,
            grantID: grant.grantID,
            txLeaseExpiresAt: nil,
            txLeaseRenewalSeconds: nil,
            error: StructuredError(
                code: "tx.revoked",
                message: "Core revoked the active transmit grant.",
                retryable: true
            )
        )
        try await transport.send(ArcCommandMessageCodec.encode(.txDecision(decision)))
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