import Foundation

public enum ArcSessionError: Error, Sendable {
    case transportTimeout
    case unexpectedMessage(kind: String)
    case authFailed
    case mediaNegotiationFailed
    case directoryTransmitDenied(ArcDirectorySelectionFailure)
    case signalingHandshakeFailed(code: String)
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
    private var awaitedWelcomeRequestID: String?
    private var signalingHandshakeIngressActive = false
    private var handshakeIngressOwnerAttemptID: UInt64 = 0
    private var signalingHandshakeEpoch: UInt64 = 0
    private var pendingHandshakeWelcome: HubWelcome?
    private var signalingHandshakeTerminalDenied = false
    /// Bumped when recycling signaling (disconnect / pre-connect) to retire parked generic reads.
    private var signalingConnectionGeneration: UInt64 = 0
    /// Active session commit boundary — ignores stale reader-stop from prior sockets.
    private var sessionBoundSignalingConnectionGeneration: UInt64?
    private var handshakeOutstandingReceive: HandshakeReceiveScope?
    private var handshakePendingReceive: HandshakePendingReceive?
    private var pttLeaseExpiryTask: Task<Void, Never>?
    private var pttLifecycle = ArcPTTLifecycle()
    internal private(set) var labRenewConfirmationsApplied = 0
    @MainActor public weak var pttCommitObserver: ArcPTTCommitObserver?
    private let now: @Sendable () -> Date
    private let scheduleDelay: @Sendable (TimeInterval) async -> Void
    private let signalingHandshakeTimeoutSeconds: TimeInterval
    private let automaticTransmitRenewals: Bool
    private let deferTransmitLeaseExpiryToManualEvaluation: Bool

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
        now: @escaping @Sendable () -> Date = { Date() },
        scheduleDelay: @escaping @Sendable (TimeInterval) async -> Void = { interval in
            try? await Task.sleep(for: .seconds(interval))
        },
        signalingHandshakeTimeoutSeconds: TimeInterval = ArcCommandConstants.signalingHandshakeTimeoutSeconds,
        automaticTransmitRenewals: Bool = true,
        deferTransmitLeaseExpiryToManualEvaluation: Bool = false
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
        self.scheduleDelay = scheduleDelay
        self.signalingHandshakeTimeoutSeconds = signalingHandshakeTimeoutSeconds
        self.automaticTransmitRenewals = automaticTransmitRenewals
        self.deferTransmitLeaseExpiryToManualEvaluation = deferTransmitLeaseExpiryToManualEvaluation
    }

    /// Hold-generation snapshot for UI that suspends on haptic/feedback before sending `tx.request`.
    public func pttHoldGeneration() -> UInt64 {
        pttLifecycle.holdGeneration
    }

    internal var testFencedTxRequestMessageIDs: Set<String> {
        pttLifecycle.fencedRequestMessageIDs
    }

    internal var testPendingRenewMessageID: String? {
        pttLifecycle.pendingRenewMessageID
    }

    internal var testAdoptedGrantRequestMessageID: String? {
        pttLifecycle.adoptedGrantRequestMessageID
    }

    internal var testAdoptedGrantExpiresAt: Date? {
        pttLifecycle.adoptedGrantExpiresAt
    }

    internal func ingestDataForTest(_ data: Data) async throws {
        try await ingestData(data)
    }

    internal var pendingHandshakeWelcomeForTest: HubWelcome? {
        pendingHandshakeWelcome
    }

    internal var testHandshakeIngressOwnerAttemptID: UInt64 {
        handshakeIngressOwnerAttemptID
    }

    internal var testSignalingHandshakeIngressActive: Bool {
        signalingHandshakeIngressActive
    }

    internal func labBeginSignalingHandshakeAttemptForTest() -> UInt64 {
        beginSignalingHandshakeAttempt()
    }

    internal func labEndSignalingHandshakeAttemptForTest(_ attemptID: UInt64) {
        endSignalingHandshakeAttempt(attemptID)
    }

    /// Marks the current signaling socket generation as session-committed (unit tests only).
    internal func labBindActiveSignalingSessionForTest() {
        sessionBoundSignalingConnectionGeneration = signalingConnectionGeneration
    }

    internal var labSignalingConnectionGenerationForTest: UInt64 {
        signalingConnectionGeneration
    }

    /// Simulates reconnect without racing mock transports (unit tests only).
    internal func labSimulateReconnectedSignalingSessionForTest() async {
        signalingConnectionGeneration &+= 1
        sessionBoundSignalingConnectionGeneration = signalingConnectionGeneration
    }

    #if DEBUG
    internal var labReaderStoppedFailSafeCheckpoint: (@Sendable () async -> Void)?
    #endif

    /// Mock Hub / lab: current `client.hello` welcome and matching initial lease are committed.
    public func labHasCompletedWelcomeHandshake() async -> Bool {
        guard await store.snapshot.phase == .active,
              await store.snapshot.welcome != nil,
              await store.snapshot.sessionLeaseToken != nil
        else { return false }
        return true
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
        guard ArcSignalingConnectionPolicy.redirectURIApproved(configuration.oidc.redirectURI) else {
            throw ArcSessionError.authFailed
        }
        let profileAuthorized = Self.discoveryMatchesConfiguredTrust(doc: doc, configuration: configuration)
        guard profileAuthorized else {
            throw ArcSessionError.authFailed
        }
        let signalingPolicy = Self.signalingConnectionPolicy(configuration: configuration)
        try signalingPolicy.validateApprovedSignalingAuthority(doc.signalingURL)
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

        let handshakeAttemptID = beginSignalingHandshakeAttempt()
        defer { endSignalingHandshakeAttempt(handshakeAttemptID) }

        do {
            try await recycleSignalingTransportBeforeHandshakeConnect(attemptID: handshakeAttemptID)

            await store.apply { $0.phase = .connectingSignaling }
            await diagnosticsCollector?.recordPhase(.connectingSignaling, at: now())
            try await signaling.connect(
                url: doc.signalingURL,
                options: ArcSignalingConnectOptions(
                    bearerAuthorization: bearer,
                    profileAuthorized: profileAuthorized
                )
            )
            await alignSignalingConnectionGenerationWithTransport()
            guard signalingHandshakeEpoch == handshakeAttemptID else {
                throw ArcSessionError.signalingHandshakeFailed(code: "handshake.superseded")
            }
            if let labTransport = signaling as? InMemorySignalingTransport {
                await labTransport.resetLink()
            }

            let hello = makeClientHello()
            awaitedWelcomeRequestID = hello.header.messageID
            try await signaling.send(try ArcCommandMessageCodec.encode(.clientHello(hello)))
            guard signalingHandshakeEpoch == handshakeAttemptID else {
                throw ArcSessionError.signalingHandshakeFailed(code: "handshake.superseded")
            }

            await store.apply { $0.phase = .awaitingWelcome }
            await diagnosticsCollector?.recordPhase(.awaitingWelcome, at: now())
            try await runSignalingHandshakeIngressLoop(attemptID: handshakeAttemptID)
        } catch {
            if signalingHandshakeEpoch == handshakeAttemptID {
                await signaling.disconnect()
            }
            throw error
        }
    }

    public func disconnect() async {
        heartbeatTask?.cancel()
        renewTask?.cancel()
        pttLeaseExpiryTask?.cancel()
        await fenceTransmitSession()
        localLeases.revokeAll()
        credentials.wipe()
        pendingAuth.cancel()
        awaitedWelcomeRequestID = nil
        signalingHandshakeEpoch &+= 1
        handshakeIngressOwnerAttemptID = 0
        signalingHandshakeIngressActive = false
        pendingHandshakeWelcome = nil
        signalingHandshakeTerminalDenied = false
        signalingConnectionGeneration &+= 1
        sessionBoundSignalingConnectionGeneration = nil
        retireAbandonedHandshakeReceiveState()
        inboundQueue.removeAll()
        if let labTransport = signaling as? InMemorySignalingTransport {
            await labTransport.resetLink()
        }
        await signaling.disconnect()
        await store.apply {
            $0.phase = .disconnected
            $0.welcome = nil
            $0.sessionAffinityID = nil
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

    /// Fence pending work first; optional release follows without accepting new grants.
    public func cancelPTTRequest() async {
        let grantToRelease = pttLifecycle.activeGrantID
        await fenceTransmitSession()
        if let grantToRelease {
            await orphanRelease(grantID: grantToRelease)
        }
    }

    public func requestPTT(channelID: String, idempotencyKey: String, wireNonce: String) async throws {
        guard let token = await store.snapshot.sessionLeaseToken else { return }
        if let failure = await directoryStore.transmitFailure(for: channelID, now: now()) {
            throw ArcSessionError.directoryTransmitDenied(failure)
        }
        let emitted = now()
        let messageID = ArcIDs.newMessageID()
        pttLifecycle.beginPendingRequest(messageID: messageID)
        let seq = pttLifecycle.signalingSeq
        let req = TxRequest(
            kind: TxRequest.kind,
            header: MessageHeader(
                schemaVersion: ArcCommandConstants.schemaVersion,
                messageID: messageID,
                emittedAt: emitted,
                bootID: configuration.sessionBootID,
                seq: seq,
                source: MessageSource(module: "arc-cmd-client", version: "0.0.0-sdk")
            ),
            leaseToken: token,
            channelID: channelID,
            idempotencyKey: idempotencyKey,
            deadline: emitted.addingTimeInterval(30),
            wireNonce: wireNonce
        )
        await commitPTT(.requesting)
        try await signaling.send(try ArcCommandMessageCodec.encode(.txRequest(req)))
        if let historyStore {
            await ArcTransmissionHistoryIngest.ingestTxRequest(req, store: historyStore, directory: directoryStore, now: now())
        }
    }

    public func releasePTT(grantID: String, wireNonce: String) async throws {
        try await touchUpReleasePTT(grantID: grantID, wireNonce: wireNonce)
    }

    /// Normal touch-up: fence hold and stop renewals before attempting wire release (#530).
    public func touchUpReleasePTT(grantID: String, wireNonce: String) async throws {
        renewTask?.cancel()
        pttLeaseExpiryTask?.cancel()
        activeTxLease = nil
        let releaseMessageID = ArcIDs.newMessageID()
        pttLifecycle.beginPendingRelease(messageID: releaseMessageID, grantID: grantID)
        pttLifecycle.clearActive()
        pttLifecycle.clearPendingRenew()
        await commitPTT(.idle)
        guard let token = await store.snapshot.sessionLeaseToken else { return }
        let release = TxRelease(
            kind: TxRelease.kind,
            header: MessageHeader(
                schemaVersion: ArcCommandConstants.schemaVersion,
                messageID: releaseMessageID,
                emittedAt: now(),
                bootID: configuration.sessionBootID,
                seq: bumpSignalingSeq(),
                source: MessageSource(module: "arc-cmd-client", version: "0.0.0-sdk")
            ),
            leaseToken: token,
            grantID: grantID,
            wireNonce: wireNonce
        )
        try await signaling.send(try ArcCommandMessageCodec.encode(.txRelease(release)))
    }

    public func ingestInbound() async throws {
        if signalingHandshakeIngressActive { return }
        let ingressGeneration = signalingConnectionGeneration
        do {
            let data = try await receiveSignalingPinned(toConnectionGeneration: ingressGeneration)
            guard signalingConnectionGeneration == ingressGeneration else { return }
            try await ingestData(data)
        } catch ArcSignalingTransportError.signalingReceiveSuperseded {
            return
        } catch ArcSignalingTransportError.readerStopped(let stoppedGeneration) {
            guard stoppedGeneration == ingressGeneration else { return }
            await applySignalingReaderStoppedFailSafe(forConnectionGeneration: stoppedGeneration)
            throw ArcSignalingTransportError.readerStopped(connectionGeneration: stoppedGeneration)
        }
    }

    /// Processes every message already queued on the signaling transport (no blocking wait).
    public func drainAvailableInbound() async throws {
        if signalingHandshakeIngressActive { return }
        let drainGeneration = signalingConnectionGeneration
        while let data = await receiveSignalingNonblocking(forConnectionGeneration: drainGeneration) {
            guard signalingConnectionGeneration == drainGeneration else { return }
            try await ingestData(data)
        }
        await evaluateLeaseExpiryIfDue()
        try await throwIfSignalingReaderStopped(forConnectionGeneration: drainGeneration)
    }

    private func signalingReaderStopped(forConnectionGeneration generation: UInt64) async -> Bool {
        if let instrumented = signaling as? LabInstrumentedSignalingTransport {
            return await instrumented.readerStopped(forConnectionGeneration: generation)
        }
        if let buffered = signaling as? ArcSignalingBufferedTransport {
            return await buffered.readerStopped(forConnectionGeneration: generation)
        }
        return false
    }

    private func applySignalingReaderStoppedFailSafe(forConnectionGeneration generation: UInt64) async {
        guard sessionBoundSignalingConnectionGeneration == generation,
              signalingConnectionGeneration == generation
        else {
            return
        }
        let ownedTransportGeneration: UInt64
        if let buffered = signaling as? ArcSignalingBufferedTransport {
            ownedTransportGeneration = await buffered.connectionGeneration()
        } else {
            ownedTransportGeneration = 0
        }
        sessionBoundSignalingConnectionGeneration = nil
        heartbeatTask?.cancel()
        heartbeatTask = nil
        renewTask?.cancel()
        pttLeaseExpiryTask?.cancel()
        await fenceTransmitSession()
        guard signalingConnectionGeneration == generation else { return }
        #if DEBUG
        if let checkpoint = labReaderStoppedFailSafeCheckpoint {
            await checkpoint()
        }
        #endif
        guard signalingConnectionGeneration == generation else { return }
        localLeases.revokeAll()
        inboundQueue.removeAll()
        let retiredGeneration = generation &+ 1
        signalingConnectionGeneration = retiredGeneration
        guard signalingConnectionGeneration == retiredGeneration else { return }
        await store.apply {
            $0.phase = .disconnected
            $0.welcome = nil
            $0.sessionAffinityID = nil
            $0.sessionLeaseToken = nil
            $0.sessionScopes = []
        }
        guard signalingConnectionGeneration == retiredGeneration,
              sessionBoundSignalingConnectionGeneration == nil
        else {
            return
        }
        await MainActor.run {
            topologyController?.clear()
        }
        guard signalingConnectionGeneration == retiredGeneration,
              sessionBoundSignalingConnectionGeneration == nil
        else {
            return
        }
        await diagnosticsCollector?.recordPhase(.disconnected, at: now())
        await disconnectSignalingOwnedByReaderStop(
            retiredConnectionGeneration: generation,
            ownedTransportGeneration: ownedTransportGeneration
        )
    }

    private func disconnectSignalingOwnedByReaderStop(
        retiredConnectionGeneration generation: UInt64,
        ownedTransportGeneration transportGeneration: UInt64
    ) async {
        guard signalingConnectionGeneration == generation &+ 1,
              sessionBoundSignalingConnectionGeneration == nil
        else {
            return
        }
        if let buffered = signaling as? ArcSignalingBufferedTransport {
            await buffered.disconnectConnection(generation: transportGeneration)
        } else {
            await signaling.disconnect()
        }
    }

    private func throwIfSignalingReaderStopped(forConnectionGeneration generation: UInt64) async throws {
        guard await signalingReaderStopped(forConnectionGeneration: generation) else { return }
        guard signalingConnectionGeneration == generation else { return }
        await applySignalingReaderStoppedFailSafe(forConnectionGeneration: generation)
        throw ArcSignalingTransportError.readerStopped(connectionGeneration: generation)
    }

    private func receiveSignalingPinned(toConnectionGeneration generation: UInt64) async throws -> Data {
        guard signalingConnectionGeneration == generation else {
            throw ArcSignalingTransportError.signalingReceiveSuperseded(connectionGeneration: generation)
        }
        let data = try await signaling.receive()
        guard signalingConnectionGeneration == generation else {
            throw ArcSignalingTransportError.signalingReceiveSuperseded(connectionGeneration: generation)
        }
        return data
    }

    private func ingestData(_ data: Data) async throws {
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

    private func receiveSignalingNonblocking(forConnectionGeneration generation: UInt64) async -> Data? {
        if let instrumented = signaling as? LabInstrumentedSignalingTransport {
            return await instrumented.receiveNonblocking(forConnectionGeneration: generation)
        }
        if let buffered = signaling as? ArcSignalingBufferedTransport {
            return await buffered.receiveNonblocking(forConnectionGeneration: generation)
        }
        if let transport = signaling as? InMemorySignalingTransport {
            return await transport.receiveNonblocking(forConnectionGeneration: generation)
        }
        return nil
    }

    private func receiveSignalingNonblocking() async -> Data? {
        await receiveSignalingNonblocking(forConnectionGeneration: signalingConnectionGeneration)
    }

    private static func discoveryMatchesConfiguredTrust(
        doc: HubDiscoveryDocument,
        configuration: ArcSessionConfiguration
    ) -> Bool {
        guard doc.hubID == configuration.selectedHubID else { return false }
        guard doc.oidcIssuer == configuration.oidc.issuer else { return false }
        if let discoveryAudience = doc.resourceAudience {
            guard let expected = configuration.resourceAudience, discoveryAudience == expected else {
                return false
            }
        } else if configuration.resourceAudience != nil {
            return false
        }
        do {
            try signalingConnectionPolicy(configuration: configuration).validateApprovedSignalingAuthority(doc.signalingURL)
        } catch {
            return false
        }
        return true
    }

    static func signalingConnectionPolicy(configuration: ArcSessionConfiguration) -> ArcSignalingConnectionPolicy {
        ArcSignalingConnectionPolicy(
            hubBaseURL: configuration.hubBaseURL,
            approvedSignalingPort: configuration.approvedSignalingPort
        )
    }

    private func beginSignalingHandshakeAttempt() -> UInt64 {
        signalingHandshakeEpoch &+= 1
        let attemptID = signalingHandshakeEpoch
        handshakeIngressOwnerAttemptID = attemptID
        signalingHandshakeIngressActive = true
        pendingHandshakeWelcome = nil
        signalingHandshakeTerminalDenied = false
        return attemptID
    }

    private func recycleSignalingTransportBeforeHandshakeConnect(attemptID: UInt64) async throws {
        await signaling.disconnect()
        try assertHandshakeAttemptActive(attemptID)
        signalingConnectionGeneration &+= 1
        retireAbandonedHandshakeReceiveState()
    }

    private func alignSignalingConnectionGenerationWithTransport() async {
        if let buffered = signaling as? ArcSignalingBufferedTransport {
            signalingConnectionGeneration = await buffered.connectionGeneration()
        }
    }

    private func retireAbandonedHandshakeReceiveState() {
        handshakeOutstandingReceive = nil
        handshakePendingReceive = nil
    }

    private func endSignalingHandshakeAttempt(_ attemptID: UInt64) {
        if handshakeIngressOwnerAttemptID == attemptID {
            handshakeIngressOwnerAttemptID = 0
            signalingHandshakeIngressActive = false
        }
        if handshakeOutstandingReceive?.attemptID == attemptID {
            handshakeOutstandingReceive = nil
        }
        if handshakePendingReceive?.scope.attemptID == attemptID {
            handshakePendingReceive = nil
        }
    }

    private func assertHandshakeAttemptActive(_ attemptID: UInt64) throws {
        guard signalingHandshakeEpoch == attemptID,
              handshakeIngressOwnerAttemptID == attemptID
        else {
            throw ArcSessionError.signalingHandshakeFailed(code: "handshake.superseded")
        }
    }

    private func clearHandshakeOutstandingIfMatches(_ scope: HandshakeReceiveScope) {
        if handshakeOutstandingReceive == scope {
            handshakeOutstandingReceive = nil
        }
    }

    private func handshakeOutstandingBlocksIngress() -> Bool {
        guard let outstanding = handshakeOutstandingReceive else { return false }
        return outstanding.connectionGeneration == signalingConnectionGeneration
    }

    private func takeHandshakePendingReceive(for attemptID: UInt64) -> Data? {
        guard let pending = handshakePendingReceive,
              pending.scope.connectionGeneration == signalingConnectionGeneration,
              pending.scope.attemptID == attemptID
        else {
            return nil
        }
        handshakePendingReceive = nil
        return pending.data
    }

    private func handleLateHandshakeReceive(_ data: Data, scope: HandshakeReceiveScope) {
        clearHandshakeOutstandingIfMatches(scope)
        guard signalingHandshakeIngressActive,
              handshakeIngressOwnerAttemptID == scope.attemptID,
              signalingHandshakeEpoch == scope.attemptID,
              scope.connectionGeneration == signalingConnectionGeneration
        else {
            return
        }
        guard handshakePendingReceive == nil else { return }
        handshakePendingReceive = HandshakePendingReceive(scope: scope, data: data)
    }

    private func receiveSignalingAwaitingWithDeadline(
        attemptID: UInt64,
        wallDeadline: Date,
        logicalDeadline: Date
    ) async throws -> Data {
        try assertHandshakeAttemptActive(attemptID)
        if let pending = takeHandshakePendingReceive(for: attemptID) {
            return pending
        }
        guard !handshakeOutstandingBlocksIngress() else {
            throw ArcSessionError.transportTimeout
        }
        let remaining = min(
            wallDeadline.timeIntervalSince(Date()),
            logicalDeadline.timeIntervalSince(now())
        )
        if remaining <= 0 {
            throw ArcSessionError.transportTimeout
        }
        let scope = HandshakeReceiveScope(
            connectionGeneration: signalingConnectionGeneration,
            attemptID: attemptID
        )
        handshakeOutstandingReceive = scope
        return try await withCheckedThrowingContinuation { continuation in
            let gate = HandshakeReceiveFirstWinsGate(continuation: continuation)
            let timerTask = Task { @MainActor in
                await self.scheduleDelay(remaining)
                if gate.complete(with: .failure(ArcSessionError.transportTimeout)) {
                    // Abandoned `receive()` may still finish; `handleLateHandshakeReceive` stashes or drops.
                }
            }
            Task { @MainActor in
                do {
                    let data = try await self.signaling.receive()
                    if gate.complete(with: .success(data)) {
                        timerTask.cancel()
                        self.clearHandshakeOutstandingIfMatches(scope)
                    } else {
                        self.handleLateHandshakeReceive(data, scope: scope)
                    }
                } catch {
                    if gate.complete(with: .failure(error)) {
                        timerTask.cancel()
                    }
                    self.clearHandshakeOutstandingIfMatches(scope)
                }
            }
        }
    }

    private func ingestOneWhileHandshakeOwner(
        attemptID: UInt64,
        wallDeadline: Date,
        logicalDeadline: Date
    ) async throws -> Bool {
        try assertHandshakeAttemptActive(attemptID)
        let data: Data?
        if let pending = takeHandshakePendingReceive(for: attemptID) {
            data = pending
        } else if let nonblocking = await receiveSignalingNonblocking() {
            data = nonblocking
        } else if signaling is InMemorySignalingTransport
                    || signaling is LabInstrumentedSignalingTransport
                    || signaling is ArcSignalingBufferedTransport {
            return false
        } else if handshakeOutstandingBlocksIngress() {
            return false
        } else {
            do {
                data = try await receiveSignalingAwaitingWithDeadline(
                    attemptID: attemptID,
                    wallDeadline: wallDeadline,
                    logicalDeadline: logicalDeadline
                )
            } catch ArcSessionError.transportTimeout {
                return false
            }
        }
        guard let data else { return false }
        try assertHandshakeAttemptActive(attemptID)
        try await ingestData(data)
        try assertHandshakeAttemptActive(attemptID)
        return true
    }

    private func runSignalingHandshakeIngressLoop(attemptID: UInt64) async throws {
        let wallDeadline = Date().addingTimeInterval(signalingHandshakeTimeoutSeconds)
        let logicalDeadline = now().addingTimeInterval(signalingHandshakeTimeoutSeconds)
        while Date() < wallDeadline, now() < logicalDeadline {
            try assertHandshakeAttemptActive(attemptID)
            if signalingHandshakeTerminalDenied {
                throw ArcSessionError.signalingHandshakeFailed(code: "lease.denied")
            }
            if await labHasCompletedWelcomeHandshake() {
                return
            }
            if try await ingestOneWhileHandshakeOwner(
                attemptID: attemptID,
                wallDeadline: wallDeadline,
                logicalDeadline: logicalDeadline
            ) {
                continue
            }
            let remaining = min(
                wallDeadline.timeIntervalSince(Date()),
                logicalDeadline.timeIntervalSince(now())
            )
            if remaining <= 0 { break }
            await scheduleDelay(min(0.005, remaining))
        }
        if pendingHandshakeWelcome != nil, await store.snapshot.sessionLeaseToken == nil {
            throw ArcSessionError.signalingHandshakeFailed(code: "lease.missing")
        }
        throw ArcSessionError.signalingHandshakeFailed(code: "handshake.timeout")
    }

    private func finalizeSignalingHandshake(
        _ welcome: HubWelcome,
        grant: SessionLeaseGrant,
        handshakeFence: UInt64?
    ) async throws {
        if let handshakeFence {
            guard signalingHandshakeEpoch == handshakeFence,
                  handshakeIngressOwnerAttemptID == handshakeFence
            else {
                return
            }
        }
        localLeases.grant(
            token: grant.leaseToken,
            expiresAt: grant.expiresAt,
            scopes: Set(grant.scopes),
            now: now()
        )
        await store.apply {
            $0.welcome = welcome
            $0.sessionAffinityID = welcome.sessionAffinityID
            $0.sessionLeaseToken = grant.leaseToken
            $0.sessionScopes = Set(grant.scopes)
            $0.phase = .active
        }
        if let handshakeFence {
            guard signalingHandshakeEpoch == handshakeFence,
                  handshakeIngressOwnerAttemptID == handshakeFence
            else {
                return
            }
        }
        pendingHandshakeWelcome = nil
        awaitedWelcomeRequestID = nil
        await diagnosticsCollector?.recordPhase(.active, at: now())
        sessionBoundSignalingConnectionGeneration = signalingConnectionGeneration
        if let correlation = welcome.header.correlationID {
            await diagnosticsCollector?.bindSessionCorrelation(correlation)
        }
        startHeartbeat(interval: welcome.heartbeatIntervalSeconds)
        if grant.scopes.contains(.directoryRead) {
            try? await directoryCoordinator.subscribe(leaseToken: grant.leaseToken)
            if let handshakeFence {
                guard signalingHandshakeEpoch == handshakeFence,
                      handshakeIngressOwnerAttemptID == handshakeFence
                else {
                    return
                }
            }
        }
    }

    private func processNextInbound() async throws {
        if let msg = inboundQueue.dequeue() {
            try await dispatch(msg)
            return
        }
        try await ingestInbound()
    }

    private func dispatch(_ msg: ArcCommandMessage) async throws {
        let handshakeFence: UInt64? =
            signalingHandshakeIngressActive && handshakeIngressOwnerAttemptID != 0
            ? handshakeIngressOwnerAttemptID
            : nil
        switch msg {
        case .hubWelcome(let welcome):
            if let expected = awaitedWelcomeRequestID,
               welcome.header.requestID != expected
            {
                return
            }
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
                signalingHandshakeTerminalDenied = true
                return
            }
            if welcome.mediaTransport == .quicReserved {
                await store.apply {
                    $0.phase = .failed(code: "media.quic_rejected", message: "QUIC is not supported in v1.")
                }
                signalingHandshakeTerminalDenied = true
                return
            }
            let negotiateFence = handshakeFence ?? signalingHandshakeEpoch
            _ = try await media.negotiate(
                offer: configuration.mediaOffer,
                profile: welcome.mediaProfile,
                sessionBinding: welcome.sessionAffinityID
            )
            guard signalingHandshakeEpoch == negotiateFence else { return }
            if let handshakeFence, handshakeIngressOwnerAttemptID != handshakeFence { return }
            pendingHandshakeWelcome = welcome
        case .sessionLeaseGrant(let grant):
            guard let expected = awaitedWelcomeRequestID,
                  grant.header.requestID == expected,
                  let welcome = pendingHandshakeWelcome,
                  welcome.header.requestID == expected
            else {
                return
            }
            if let handshakeFence {
                guard signalingHandshakeEpoch == handshakeFence,
                      handshakeIngressOwnerAttemptID == handshakeFence
                else {
                    return
                }
            }
            try await finalizeSignalingHandshake(welcome, grant: grant, handshakeFence: handshakeFence)
        case .sessionLeaseDenied(let denied):
            guard let expected = awaitedWelcomeRequestID,
                  denied.header.requestID == expected
            else {
                return
            }
            await store.apply {
                $0.phase = .failed(code: denied.error.code, message: denied.error.message)
            }
            pendingHandshakeWelcome = nil
            signalingHandshakeTerminalDenied = true
        case .txDecision(let decision):
            await handleTxDecision(decision)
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
        guard automaticTransmitRenewals else { return }
        renewTask?.cancel()
        renewTask = Task { @MainActor [weak self] in
            guard let self else { return }
            while !Task.isCancelled {
                try? await self.drainAvailableInbound()
                await self.scheduleDelay(cadence)
                guard !Task.isCancelled else { break }
                try? await self.sendTransmitLeaseRenew(grantID: grantID)
            }
        }
    }

    @MainActor
  @discardableResult
    private func sendTransmitLeaseRenew(grantID: String) async throws -> Bool {
        guard let token = await store.snapshot.sessionLeaseToken else { return false }
        guard pttLifecycle.activeGrantID == grantID else { return false }
        guard let expires = pttLifecycle.leaseExpiresAt, now() < expires else {
            await expireActiveTransmitLease(grantID: grantID)
            return false
        }
        let messageID = ArcIDs.newMessageID()
        pttLifecycle.beginPendingRenew(messageID: messageID, grantID: grantID)
        let renew = TxLeaseRenew(
            kind: TxLeaseRenew.kind,
            header: MessageHeader(
                schemaVersion: ArcCommandConstants.schemaVersion,
                messageID: messageID,
                emittedAt: now(),
                bootID: configuration.sessionBootID,
                seq: bumpSignalingSeq(),
                source: MessageSource(module: "arc-cmd-client", version: "0.0.0-sdk")
            ),
            leaseToken: token,
            grantID: grantID,
            wireNonce: ArcIDs.newNonce()
        )
        try await signaling.send(try ArcCommandMessageCodec.encode(.txLeaseRenew(renew)))
        try? await drainAvailableInbound()
        return true
    }

    /// Lab/simulation: one renewal send when automatic renew loop is disabled.
    @MainActor
    internal func labSendTransmitLeaseRenew(grantID: String) async throws {
        _ = try await sendTransmitLeaseRenew(grantID: grantID)
    }

    @MainActor
  internal func evaluateTransmitLeaseExpiryNow() async {
        await evaluateLeaseExpiryIfDue()
    }

    private func bindHubGrantSessionIfNeeded() async {
        guard let key = await hubGrantSessionKey() else { return }
        if pttLifecycle.hubGrantSessionKey != key {
            pttLifecycle.bumpConnection(nowHubKey: key)
            await commitPTT(.idle)
        }
    }

    private func hubGrantSessionKey() async -> String? {
        guard let token = await store.snapshot.sessionLeaseToken,
              let affinity = await store.snapshot.sessionAffinityID
        else {
            return nil
        }
        return "\(token):\(affinity)"
    }

    private func fenceTransmitSession() async {
        pttLifecycle.fencePendingAndBumpHold()
        renewTask?.cancel()
        pttLeaseExpiryTask?.cancel()
        activeTxLease = nil
        await commitPTT(.idle)
    }

    @discardableResult
    private func bumpSignalingSeq() -> Int {
        pttLifecycle.signalingSeq &+= 1
        return pttLifecycle.signalingSeq
    }

    private func commitPTT(_ next: ArcPTTPresentationPhase) async {
        let previous = await store.snapshot.ptt
        if case (.granted(let grantA, let expA), .granted(let grantB, let expB)) = (previous, next),
           grantA == grantB
        {
            if expB <= expA { return }
        } else if previous == next {
            return
        }
        await store.apply { $0.ptt = next }
        await MainActor.run {
            pttCommitObserver?.arcPTTStateDidCommit(from: previous, to: next)
        }
    }

    @MainActor
    private func handleTxDecision(_ decision: TxDecision) async {
        let requestID = decision.header.requestID
        if pttLifecycle.isFenced(requestID: requestID) {
            if decision.status == .granted, let grantID = decision.grantID {
                await orphanRelease(grantID: grantID)
            }
            return
        }
        switch decision.status {
        case .granted:
            if let grantID = decision.grantID,
               grantID == pttLifecycle.activeGrantID,
               let origReq = pttLifecycle.adoptedGrantRequestMessageID,
               decision.header.requestID == origReq
            {
                break
            }
            if let grantID = decision.grantID,
               grantID == pttLifecycle.activeGrantID,
               pttLifecycle.activeConnectionGeneration == pttLifecycle.connectionGeneration,
               let expires = decision.txLeaseExpiresAt,
               expires == pttLifecycle.leaseExpiresAt
            {
                break
            }
            guard pttLifecycle.acceptsGrantDecision(requestID: requestID),
                  let grantID = decision.grantID,
                  let expires = decision.txLeaseExpiresAt
            else {
                if let grantID = decision.grantID {
                    await orphanRelease(grantID: grantID)
                }
                break
            }
            pttLifecycle.adoptGrant(
                grantID: grantID,
                expiresAt: expires,
                requestMessageID: requestID!
            )
            let registry = ActiveTxLeaseRegistry(
                ttlSeconds: ArcCommandConstants.activeTxLeaseTTLSeconds,
                renewalCadenceSeconds: decision.txLeaseRenewalSeconds
                    ?? ArcCommandConstants.activeTxLeaseRenewalCadenceSeconds
            )
            _ = registry.adopt(grantID: grantID, expiresAt: expires)
            activeTxLease = registry
            await commitPTT(.granted(grantID: grantID, expiresAt: expires))
            scheduleLeaseExpiryWatch(grantID: grantID, expiresAt: expires)
            startTxRenewals(
                grantID: grantID,
                cadence: decision.txLeaseRenewalSeconds ?? ArcCommandConstants.activeTxLeaseRenewalCadenceSeconds
            )
        case .denied, .expired:
            guard pttLifecycle.acceptsPendingTerminalDecision(requestID: requestID) else { break }
            pttLifecycle.clearPending()
            if let err = decision.error {
                await commitPTT(.denied(code: err.code))
            } else {
                await commitPTT(.denied(code: "tx.denied"))
            }
            activeTxLease = nil
            renewTask?.cancel()
            pttLeaseExpiryTask?.cancel()
        case .revoked:
            guard pttLifecycle.acceptsRevoked(grantID: decision.grantID) else { break }
            renewTask?.cancel()
            pttLeaseExpiryTask?.cancel()
            activeTxLease = nil
            pttLifecycle.clearActive()
            pttLifecycle.clearPendingRelease()
            await commitPTT(.idle)
        case .duplicate:
            break
        case .released:
            if pttLifecycle.isOrphanRelease(requestID: requestID) {
                break
            }
            guard pttLifecycle.acceptsReleaseDecision(requestID: requestID, grantID: decision.grantID) else {
                break
            }
            renewTask?.cancel()
            pttLeaseExpiryTask?.cancel()
            activeTxLease = nil
            pttLifecycle.clearActive()
            pttLifecycle.clearPendingRelease()
            await commitPTT(.idle)
        }
        if let historyStore {
            await ArcTransmissionHistoryIngest.ingest(
                .txDecision(decision),
                store: historyStore,
                directory: directoryStore,
                now: now()
            )
        }
    }

    @MainActor
    private func applyLabLeaseRenewalConfirmation(_ confirmation: ArcLabLeaseRenewalConfirmation) async {
        guard let token = await store.snapshot.sessionLeaseToken, confirmation.leaseToken == token else { return }
        guard pttLifecycle.acceptsLabRenewConfirmation(
            requestMessageID: confirmation.requestMessageID,
            grantID: confirmation.grantID,
            newExpiry: confirmation.txLeaseExpiresAt
        ) else {
            return
        }
        guard case .granted = await store.snapshot.ptt else { return }
        pttLifecycle.markRenewConsumed(
            requestMessageID: confirmation.requestMessageID,
            newExpiry: confirmation.txLeaseExpiresAt
        )
        _ = activeTxLease?.adopt(grantID: confirmation.grantID, expiresAt: confirmation.txLeaseExpiresAt)
        await commitPTT(.granted(grantID: confirmation.grantID, expiresAt: confirmation.txLeaseExpiresAt))
        scheduleLeaseExpiryWatch(grantID: confirmation.grantID, expiresAt: confirmation.txLeaseExpiresAt)
        labRenewConfirmationsApplied += 1
        await evaluateLeaseExpiryIfDue()
    }

    @MainActor
    private func evaluateLeaseExpiryIfDue() async {
        guard let grantID = pttLifecycle.activeGrantID,
              let expires = pttLifecycle.leaseExpiresAt,
              now() >= expires
        else {
            return
        }
        await expireActiveTransmitLease(grantID: grantID)
    }

    @MainActor
    private func scheduleLeaseExpiryWatch(grantID: String, expiresAt: Date) {
        guard !deferTransmitLeaseExpiryToManualEvaluation else { return }
        pttLeaseExpiryTask?.cancel()
        pttLeaseExpiryTask = Task { [weak self] in
            guard let self else { return }
            let delay = expiresAt.timeIntervalSince(self.now())
            if delay > 0 {
                await self.scheduleDelay(delay)
            }
            guard !Task.isCancelled else { return }
            guard self.pttLifecycle.activeGrantID == grantID,
                  self.pttLifecycle.leaseExpiresAt == expiresAt
            else {
                return
            }
            await self.expireActiveTransmitLease(grantID: grantID)
        }
    }

    @MainActor
    private func expireActiveTransmitLease(grantID: String) async {
        guard pttLifecycle.activeGrantID == grantID else { return }
        renewTask?.cancel()
        pttLeaseExpiryTask?.cancel()
        activeTxLease = nil
        pttLifecycle.clearActive()
        await commitPTT(.idle)
    }

    private func orphanRelease(grantID: String) async {
        guard let token = await store.snapshot.sessionLeaseToken else { return }
        let messageID = ArcIDs.newMessageID()
        await MainActor.run {
            pttLifecycle.recordOrphanRelease(requestID: messageID)
        }
        let release = TxRelease(
            kind: TxRelease.kind,
            header: MessageHeader(
                schemaVersion: ArcCommandConstants.schemaVersion,
                messageID: messageID,
                emittedAt: now(),
                bootID: configuration.sessionBootID,
                seq: bumpSignalingSeq(),
                source: MessageSource(module: "arc-cmd-client", version: "0.0.0-sdk")
            ),
            leaseToken: token,
            grantID: grantID,
            wireNonce: ArcIDs.newNonce()
        )
        try? await signaling.send(try ArcCommandMessageCodec.encode(.txRelease(release)))
    }
}

extension ArcSessionCoordinator: ArcLabLeaseRenewalConfirming {
    @MainActor
    public func confirmLabLeaseRenewal(_ confirmation: ArcLabLeaseRenewalConfirmation) async {
        await applyLabLeaseRenewalConfirmation(confirmation)
    }
}

private struct HandshakeReceiveScope: Equatable {
    var connectionGeneration: UInt64
    var attemptID: UInt64
}

private struct HandshakePendingReceive {
    var scope: HandshakeReceiveScope
    var data: Data
}

private final class HandshakeReceiveFirstWinsGate: @unchecked Sendable {
    private let lock = NSLock()
    private var continuation: CheckedContinuation<Data, Error>?

    init(continuation: CheckedContinuation<Data, Error>) {
        self.continuation = continuation
    }

    /// Resumes the awaited handshake read at most once; returns whether this call won.
    func complete(with result: Result<Data, Error>) -> Bool {
        lock.lock()
        defer { lock.unlock() }
        guard let continuation else { return false }
        self.continuation = nil
        switch result {
        case .success(let data):
            continuation.resume(returning: data)
        case .failure(let error):
            continuation.resume(throwing: error)
        }
        return true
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