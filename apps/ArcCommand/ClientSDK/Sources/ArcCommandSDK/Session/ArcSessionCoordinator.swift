import Foundation

public enum ArcSessionError: Error, Sendable {
    case transportTimeout
    case unexpectedMessage(kind: String)
    case authFailed
    case mediaNegotiationFailed
    case directoryTransmitDenied(ArcDirectorySelectionFailure)
}

/// Session lifecycle against injected transports (UI reads `ArcSessionStateStore` only).
public final class ArcSessionCoordinator: @unchecked Sendable {
    public let store: ArcSessionStateStore
    public let directoryStore: ArcDirectoryStore
    public var historyStore: ArcTransmissionHistoryStore?
    public var topologyController: ArcTopologyController?
    public var diagnosticsCollector: ArcDiagnosticsCollector?
    public private(set) var configuration: ArcSessionConfiguration

    private let discovery: HTTPSDiscoveryClient
    private let signaling: ArcSignalingTransport
    private let auth: OIDCAuthClient
    private let credentials: SessionCredentialVault
    private let pendingAuth: OIDCPendingAuthorizationStore
    private let lifecycle: ProfileSessionLifecycle
    private let media: ArcMediaNegotiator
    private var inboundQueue = BoundedQueue<ArcCommandMessage>(capacity: 128)
    private var localLeases = LeaseRegistry()
    private lazy var directoryCoordinator: ArcDirectoryCoordinator = ArcDirectoryCoordinator(
        signaling: signaling,
        leases: localLeases,
        sessionBootID: { [weak self] in self?.configuration.sessionBootID ?? "" },
        now: now
    )
    private var activeTxLease: ActiveTxLeaseRegistry?
    private var heartbeatTask: Task<Void, Never>?
    private var renewTask: Task<Void, Never>?
    private let now: @Sendable () -> Date

    public init(
        configuration: ArcSessionConfiguration,
        store: ArcSessionStateStore,
        directoryStore: ArcDirectoryStore,
        discovery: HTTPSDiscoveryClient,
        signaling: ArcSignalingTransport,
        auth: OIDCAuthClient = LabOIDCAuthClient(),
        credentials: SessionCredentialVault = SessionCredentialVault(),
        pendingAuth: OIDCPendingAuthorizationStore = OIDCPendingAuthorizationStore(),
        lifecycle: ProfileSessionLifecycle = ProfileSessionLifecycle(),
        media: ArcMediaNegotiator = MockMediaNegotiator(),
        now: @escaping @Sendable () -> Date = { Date() }
    ) {
        self.configuration = configuration
        self.store = store
        self.directoryStore = directoryStore
        self.discovery = discovery
        self.signaling = signaling
        self.auth = auth
        self.credentials = credentials
        self.pendingAuth = pendingAuth
        self.lifecycle = lifecycle
        self.media = media
        self.now = now
    }

    public func connect() async throws {
        await diagnosticsCollector?.bindSessionCorrelation(configuration.sessionBootID)
        await diagnosticsCollector?.recordPhase(.discovering, at: now())
        await store.apply {
            $0.phase = .discovering
            $0.selectedHubID = configuration.selectedHubID
            $0.ptt = .idle
        }
        let doc = try await discovery.fetchDiscovery(baseURL: configuration.hubBaseURL)
        guard doc.hubID == configuration.selectedHubID else {
            throw ArcSessionError.authFailed
        }
        guard doc.oidcIssuer == configuration.oidc.issuer else {
            throw ArcSessionError.authFailed
        }
        await store.apply { $0.phase = .authenticating }
        await diagnosticsCollector?.recordPhase(.authenticating, at: now())
        let profileID = configuration.profileID ?? configuration.clientInstallID
        let challenge = auth.makePKCEChallenge()
        _ = try pendingAuth.begin(profileID: profileID, challenge: challenge, now: now())
        _ = try await auth.beginAuthorization(config: configuration.oidc, challenge: challenge)
        let pending = try pendingAuth.consume(profileID: profileID)
        let tokenResponse = try await auth.exchangeCode(
            config: configuration.oidc,
            code: "lab-code",
            verifier: pending.challenge.verifier
        )
        let subject = tokenResponse.operatorSubject ?? profileID
        credentials.setAccessSession(
            accessToken: tokenResponse.accessToken,
            expiresIn: tokenResponse.expiresIn,
            idToken: tokenResponse.idToken,
            operatorSubject: subject,
            now: now()
        )
        guard let bearer = credentials.bearerAuthorizationValue(now: now()) else {
            throw ArcSessionError.authFailed
        }

        await store.apply { $0.phase = .connectingSignaling }
        await diagnosticsCollector?.recordPhase(.connectingSignaling, at: now())
        try await signaling.connect(
            url: doc.signalingURL,
            options: ArcSignalingConnectOptions(bearerAuthorization: bearer)
        )

        let hello = makeClientHello()
        try await signaling.send(try ArcCommandMessageCodec.encode(.clientHello(hello)))

        await store.apply { $0.phase = .awaitingWelcome }
        await diagnosticsCollector?.recordPhase(.awaitingWelcome, at: now())
        try await drainInboundUntilWelcome()
    }

    public func disconnect() async {
        heartbeatTask?.cancel()
        renewTask?.cancel()
        localLeases.revokeAll()
        activeTxLease = nil
        credentials.wipe()
        pendingAuth.cancel()
        await signaling.disconnect()
        await store.apply {
            $0.phase = .disconnected
            $0.sessionLeaseToken = nil
            $0.sessionScopes = []
            $0.ptt = .idle
        }
        await MainActor.run {
            topologyController?.clear()
        }
        await diagnosticsCollector?.recordPhase(.disconnected, at: now())
    }

    public func logout() async {
        await disconnect()
        if let profileID = configuration.profileID {
            await lifecycle.logout(profileID: profileID, credentials: credentials, pending: pendingAuth)
        }
    }

    /// Break-before-make reconnect: may restore session affinity; never restores TX grant.
    public func reconnect(sessionAffinityHint: String?) async throws {
        await diagnosticsCollector?.recordReconnectStarted(at: now())
        await disconnect()
        configuration.sessionAffinityHint = sessionAffinityHint
        configuration.sessionBootID = UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
        do {
            try await connect()
            await diagnosticsCollector?.recordReconnectFinished(success: true, at: now())
        } catch {
            await diagnosticsCollector?.recordReconnectFinished(success: false, at: now())
            throw error
        }
    }

    public func subscribeDirectory(channelIDs: [String] = [], includeOffline: Bool = true) async throws {
        guard let token = await store.snapshot.sessionLeaseToken else { return }
        try await directoryCoordinator.subscribe(
            leaseToken: token,
            channelIDs: channelIDs,
            includeOffline: includeOffline
        )
    }

    public func updateMonitorSelection(_ channelIDs: Set<String>) async throws {
        await directoryStore.setMonitorChannelIDs(channelIDs)
        guard let token = await store.snapshot.sessionLeaseToken else { return }
        try await directoryCoordinator.publishMonitorSelection(
            leaseToken: token,
            monitoringChannelIDs: Array(channelIDs).sorted()
        )
    }

  /// Sets TX destination; does not change monitor taps.
    @discardableResult
    public func setTransmitDestination(_ channelID: String?) async -> ArcDirectorySelectionFailure? {
        await directoryStore.setTransmitDestination(channelID, now: now())
    }

    public func requestPTT(channelID: String, idempotencyKey: String, wireNonce: String) async throws {
        guard let token = await store.snapshot.sessionLeaseToken else { return }
        if let failure = await directoryStore.transmitFailure(for: channelID, now: now()) {
            throw ArcSessionError.directoryTransmitDenied(failure)
        }
        let emitted = now()
        let req = TxRequest(
            kind: TxRequest.kind,
            header: MessageHeader(
                schemaVersion: ArcCommandConstants.schemaVersion,
                messageID: ArcIDs.newMessageID(),
                emittedAt: emitted,
                bootID: configuration.sessionBootID,
                seq: 1,
                source: MessageSource(module: "arc-cmd-client", version: "0.0.0-sdk")
            ),
            leaseToken: token,
            channelID: channelID,
            idempotencyKey: idempotencyKey,
            deadline: emitted.addingTimeInterval(30),
            wireNonce: wireNonce
        )
        await store.apply { $0.ptt = .requesting }
        try await signaling.send(try ArcCommandMessageCodec.encode(.txRequest(req)))
        if let historyStore {
            await ArcTransmissionHistoryIngest.ingestTxRequest(req, store: historyStore, directory: directoryStore, now: now())
        }
        try await processNextInbound()
    }

    public func releasePTT(grantID: String, wireNonce: String) async throws {
        guard let token = await store.snapshot.sessionLeaseToken else { return }
        let release = TxRelease(
            kind: TxRelease.kind,
            header: MessageHeader(
                schemaVersion: ArcCommandConstants.schemaVersion,
                messageID: ArcIDs.newMessageID(),
                emittedAt: now(),
                bootID: configuration.sessionBootID,
                seq: 0,
                source: MessageSource(module: "arc-cmd-client", version: "0.0.0-sdk")
            ),
            leaseToken: token,
            grantID: grantID,
            wireNonce: wireNonce
        )
        await store.apply { $0.ptt = .idle }
        try await signaling.send(try ArcCommandMessageCodec.encode(.txRelease(release)))
        try await processNextInbound()
    }

    public func ingestInbound() async throws {
        let data = try await signaling.receive()
        let msg = try ArcCommandMessageCodec.parse(data: data)
        inboundQueue.enqueue(msg)
        if inboundQueue.droppedCount > 0 {
            await store.apply { $0.inboundDropped = inboundQueue.droppedCount }
            await diagnosticsCollector?.recordInboundQueueOverflow(
                totalDropped: inboundQueue.droppedCount,
                at: now()
            )
        }
        await diagnosticsCollector?.recordSignalingReceive(at: now())
        try await dispatch(msg)
    }

    private func processNextInbound() async throws {
        if let msg = inboundQueue.dequeue() {
            try await dispatch(msg)
            return
        }
        try await ingestInbound()
    }

    private func drainInboundUntilWelcome() async throws {
        for _ in 0..<16 {
            do {
                try await ingestInbound()
            } catch ArcSessionError.transportTimeout {
                try await Task.sleep(for: .milliseconds(5))
                continue
            }
            if await store.snapshot.welcome != nil {
                // Pull follow-on `lease.granted` when the mock hub sends it immediately after welcome.
                for _ in 0..<4 {
                    do {
                        try await ingestInbound()
                    } catch ArcSessionError.transportTimeout {
                        break
                    }
                }
                return
            }
        }
        throw ArcSessionError.unexpectedMessage(kind: "hub.welcome")
    }

    private func dispatch(_ msg: ArcCommandMessage) async throws {
        switch msg {
        case .hubWelcome(let welcome):
            guard ArcCommandPolicy.isProtocolCompatible(
                client: ArcCommandConstants.clientProtocolVersion,
                hub: welcome.protocolVersion
            ) else {
                await store.apply {
                    $0.phase = .unsupportedProtocol(
                        client: ArcCommandConstants.clientProtocolVersion,
                        hub: welcome.protocolVersion
                    )
                }
                return
            }
            if welcome.mediaTransport == .quicReserved {
                await store.apply {
                    $0.phase = .failed(code: "media.quic_rejected", message: "QUIC is not supported in v1.")
                }
                return
            }
            _ = try await media.negotiate(
                offer: configuration.mediaOffer,
                profile: welcome.mediaProfile,
                sessionBinding: welcome.sessionAffinityID
            )
            await store.apply {
                $0.welcome = welcome
                $0.sessionAffinityID = welcome.sessionAffinityID
                $0.phase = .active
            }
            await diagnosticsCollector?.recordPhase(.active, at: now())
            if let correlation = welcome.header.correlationID {
                await diagnosticsCollector?.bindSessionCorrelation(correlation)
            }
            startHeartbeat(interval: welcome.heartbeatIntervalSeconds)
        case .sessionLeaseGrant(let grant):
            localLeases.grant(
                token: grant.leaseToken,
                expiresAt: grant.expiresAt,
                scopes: Set(grant.scopes),
                now: now()
            )
            await store.apply {
                $0.sessionLeaseToken = grant.leaseToken
                $0.sessionScopes = Set(grant.scopes)
            }
            if grant.scopes.contains(.directoryRead) {
                try? await directoryCoordinator.subscribe(leaseToken: grant.leaseToken)
            }
        case .txDecision(let decision):
            switch decision.status {
            case .granted:
                guard let grantID = decision.grantID, let expires = decision.txLeaseExpiresAt else { break }
                let registry = ActiveTxLeaseRegistry(
                    ttlSeconds: ArcCommandConstants.activeTxLeaseTTLSeconds,
                    renewalCadenceSeconds: decision.txLeaseRenewalSeconds
                        ?? ArcCommandConstants.activeTxLeaseRenewalCadenceSeconds
                )
                registry.issue(grantID: grantID, now: now())
                activeTxLease = registry
                await store.apply { $0.ptt = .granted(grantID: grantID, expiresAt: expires) }
                startTxRenewals(grantID: grantID, cadence: decision.txLeaseRenewalSeconds ?? ArcCommandConstants.activeTxLeaseRenewalCadenceSeconds)
            case .denied, .expired, .revoked:
                if let err = decision.error {
                    await store.apply { $0.ptt = .denied(code: err.code) }
                } else {
                    await store.apply { $0.ptt = .denied(code: "tx.denied") }
                }
                activeTxLease = nil
            case .duplicate:
                break
            case .released:
                await store.apply { $0.ptt = .idle }
                activeTxLease = nil
            }
            if let historyStore {
                await ArcTransmissionHistoryIngest.ingest(
                    .txDecision(decision),
                    store: historyStore,
                    directory: directoryStore,
                    now: now()
                )
            }
        case .sitePresenceBatch(let batch):
            if let historyStore {
                await ArcTransmissionHistoryIngest.ingest(
                    .sitePresenceBatch(batch),
                    store: historyStore,
                    directory: directoryStore,
                    now: now()
                )
            }
            if let topologyController {
                await ArcTopologyIngest.ingest(
                    .sitePresenceBatch(batch),
                    controller: topologyController,
                    now: now()
                )
            }
        case .directorySnapshot(let snap):
            await directoryStore.applySnapshot(snap, now: now())
            await store.apply { $0.channelStates = Dictionary(uniqueKeysWithValues: snap.channels.map { ($0.channelID, $0.state) }) }
            if let topologyController {
                await ArcTopologyIngest.ingest(
                    .directorySnapshot(snap),
                    controller: topologyController,
                    now: now()
                )
            }
        default:
            break
        }
    }

    private func makeClientHello() -> ClientHello {
        ClientHello(
            kind: ClientHello.kind,
            header: MessageHeader(
                schemaVersion: ArcCommandConstants.schemaVersion,
                messageID: ArcIDs.newMessageID(),
                emittedAt: now(),
                bootID: configuration.sessionBootID,
                seq: 0,
                source: MessageSource(module: "arc-cmd-client", version: "0.0.0-sdk")
            ),
            clientInstallID: configuration.clientInstallID,
            deviceModel: configuration.deviceModel,
            protocolVersion: ArcCommandConstants.clientProtocolVersion,
            selectedHubID: configuration.selectedHubID,
            signalingTransport: .wss,
            mediaTransport: .webrtcRtpSrtpOpus,
            authMethod: .oidcAuthorizationCodePKCE,
            mediaOffer: configuration.mediaOffer,
            operatorRef: nil,
            sessionBootID: configuration.sessionBootID,
            sessionAffinityHint: configuration.sessionAffinityHint
        )
    }

    private func startHeartbeat(interval: TimeInterval) {
        heartbeatTask?.cancel()
        heartbeatTask = Task { [weak self] in
            guard let self else { return }
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(interval))
                guard let token = await self.store.snapshot.sessionLeaseToken else { continue }
                let hb = SessionHeartbeat(
                    kind: SessionHeartbeat.kind,
                    header: MessageHeader(
                        schemaVersion: ArcCommandConstants.schemaVersion,
                        messageID: ArcIDs.newMessageID(),
                        emittedAt: self.now(),
                        bootID: self.configuration.sessionBootID,
                        seq: 0,
                        source: MessageSource(module: "arc-cmd-client", version: "0.0.0-sdk")
                    ),
                    leaseToken: token
                )
                await self.diagnosticsCollector?.recordHeartbeatSent(at: self.now())
                try? await self.signaling.send(try ArcCommandMessageCodec.encode(.sessionHeartbeat(hb)))
            }
        }
    }

    private func startTxRenewals(grantID: String, cadence: TimeInterval) {
        renewTask?.cancel()
        renewTask = Task { [weak self] in
            guard let self else { return }
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(cadence))
                guard let token = await self.store.snapshot.sessionLeaseToken else { break }
                guard let registry = self.activeTxLease, registry.isValid(grantID: grantID, now: self.now()) else {
                    await self.store.apply { $0.ptt = .idle }
                    break
                }
                let renew = TxLeaseRenew(
                    kind: TxLeaseRenew.kind,
                    header: MessageHeader(
                        schemaVersion: ArcCommandConstants.schemaVersion,
                        messageID: ArcIDs.newMessageID(),
                        emittedAt: self.now(),
                        bootID: self.configuration.sessionBootID,
                        seq: 0,
                        source: MessageSource(module: "arc-cmd-client", version: "0.0.0-sdk")
                    ),
                    leaseToken: token,
                    grantID: grantID,
                    wireNonce: ArcIDs.newNonce()
                )
                try? await self.signaling.send(try ArcCommandMessageCodec.encode(.txLeaseRenew(renew)))
            }
        }
    }
}

enum ArcIDs {
    static func newMessageID() -> String {
        String(UUID().uuidString.replacingOccurrences(of: "-", with: "").prefix(32))
    }

    static func newNonce() -> String {
        String(UUID().uuidString.replacingOccurrences(of: "-", with: "").prefix(16))
    }
}