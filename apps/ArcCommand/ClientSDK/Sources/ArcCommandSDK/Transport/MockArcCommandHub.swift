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
    private var channelStates: [String: ChannelState]
    private var seq = 0

    public init(
        welcomeTemplate: HubWelcome,
        initialChannelStates: [String: ChannelState] = [:],
        sessionGrantScopes: Set<LeaseScope> = [.monitor, .directoryRead]
    ) {
        self.transport = InMemorySignalingTransport(link: link, role: .hub)
        self.welcomeTemplate = welcomeTemplate
        self.sessionGrantScopes = sessionGrantScopes
        self.channelStates = initialChannelStates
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
        case .txRequest(let req):
            try await handleTxRequest(req, now: now)
        case .txLeaseRenew(let renew):
            _ = txLeases.renew(grantID: renew.grantID, now: now)
        case .txRelease(let release):
            txLeases.release(grantID: release.grantID)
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

        seq += 1
        let grant = SessionLeaseGrant(
            kind: SessionLeaseGrant.kind,
            header: MessageHeader(
                schemaVersion: ArcCommandConstants.schemaVersion,
                messageID: "lease\(String(format: "%04d", seq))",
                emittedAt: now,
                bootID: welcome.header.bootID,
                seq: seq,
                source: MessageSource(module: "arc-cmd-hub", version: "0.0.0-mock")
            ),
            leaseToken: "lease_token_abc123def456ghi789",
            expiresAt: now.addingTimeInterval(ArcCommandConstants.sessionLeaseWallSeconds),
            scopes: Array(sessionGrantScopes),
            renewable: true,
            heartbeatIntervalSeconds: welcome.heartbeatIntervalSeconds,
            sessionLeaseWallSeconds: welcome.sessionLeaseWallSeconds
        )
        leases.grant(
            token: grant.leaseToken,
            expiresAt: grant.expiresAt,
            scopes: Set(grant.scopes),
            now: now
        )
        try await transport.send(ArcCommandMessageCodec.encode(.sessionLeaseGrant(grant)))
    }

    private func handleTxRequest(_ req: TxRequest, now: Date) async throws {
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

    public func setChannelState(_ channelID: String, _ state: ChannelState) {
        channelStates[channelID] = state
    }

    public func revokeSession() {
        leases.revokeAll()
    }
}