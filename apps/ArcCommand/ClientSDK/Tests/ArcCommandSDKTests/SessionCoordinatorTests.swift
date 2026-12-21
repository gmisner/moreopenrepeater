import Foundation
import Testing
@testable import ArcCommandSDK

@Test @MainActor func mockHubSessionConnectAndPTTGrant() async throws {
    let welcomeData = try loadFixture("arc_command_hub_welcome.json")
    guard case .hubWelcome(let template) = try ArcCommandMessageCodec.parse(data: welcomeData) else {
        Issue.record("bad welcome fixture")
        return
    }

    let hub = MockArcCommandHub(
        welcomeTemplate: template,
        initialChannelStates: ["site_27175.main": .online],
        sessionGrantScopes: [.monitor, .directoryRead, .pttRequest]
    )
    let clientTransport = InMemorySignalingTransport(link: hub.link, role: .client)
    let discovery = StaticDiscoveryClient(
        document: HubDiscoveryDocument(
            hubID: template.hubID,
            signalingURL: URL(string: "wss://hub.example-club/signaling")!,
            oidcIssuer: URL(string: "https://auth.example-club/realms/mor")!
        )
    )
    let store = ArcSessionStateStore()
    let directoryStore = ArcDirectoryStore()
    let config = ArcSessionConfiguration(
        hubBaseURL: URL(string: "https://hub.example-club")!,
        selectedHubID: template.hubID,
        clientInstallID: "d4e5f60718293a4b5c6d7e8f901234ab",
        sessionBootID: "sessboot0000000000000000000001",
        oidc: OIDCConfiguration(
            issuer: URL(string: "https://auth.example-club/realms/mor")!,
            clientID: "arc-command-ios",
            redirectURI: URL(string: "com.mor.arccommand:/oauth")!
        )
    )
    let coordinator = ArcSessionCoordinator(
        configuration: config,
        store: store,
        directoryStore: directoryStore,
        discovery: discovery,
        signaling: clientTransport,
        now: { ArcCommandDates.parse("2026-12-14T20:01:00Z")! },
        scheduleDelay: { _ in },
        signalingHandshakeTimeoutSeconds: 0.25,
        automaticTransmitRenewals: false,
        deferTransmitLeaseExpiryToManualEvaluation: true
    )

    let now = ArcCommandDates.parse("2026-12-14T20:01:00Z")!
    hub.labLeaseRenewalConfirming = coordinator
    try await LabSignalingTestPump.connectSession(
        hub: hub,
        coordinator: coordinator,
        store: store,
        directoryStore: directoryStore,
        now: now
    )

    #expect(store.snapshot.phase == .active)
    #expect(store.snapshot.sessionLeaseToken?.hasPrefix("lease_token_") == true)
    #expect(store.snapshot.ptt == .idle)

    try await coordinator.requestPTT(
        channelID: "site_27175.main",
        idempotencyKey: "ptt-hold-2026-12-14T20:01:00Z-gearm",
        wireNonce: "nonce001122334455"
    )
    try await LabSignalingTestPump.pumpUntil(hub: hub, coordinator: coordinator, now: now) {
        if case .granted = store.snapshot.ptt { return true }
        return false
    }

    if case .granted = store.snapshot.ptt {
        // ok
    } else {
        Issue.record("expected granted PTT after core grant simulation")
    }
}

@Test @MainActor func reconnectDoesNotRestoreTx() async throws {
    let welcomeData = try loadFixture("arc_command_hub_welcome.json")
    guard case .hubWelcome(let template) = try ArcCommandMessageCodec.parse(data: welcomeData) else { return }

    let hub = MockArcCommandHub(
        welcomeTemplate: template,
        initialChannelStates: ["site_27175.main": .online],
        sessionGrantScopes: [.monitor, .directoryRead, .pttRequest]
    )
    let clientTransport = InMemorySignalingTransport(link: hub.link, role: .client)
    let discovery = StaticDiscoveryClient(
        document: HubDiscoveryDocument(
            hubID: template.hubID,
            signalingURL: URL(string: "wss://hub.example-club/signaling")!,
            oidcIssuer: URL(string: "https://auth.example-club/realms/mor")!
        )
    )
    let store = ArcSessionStateStore()
    let directoryStore = ArcDirectoryStore()
    let contractInstant = ArcCommandDates.parse("2026-12-14T20:01:00Z")!
    let config = ArcSessionConfiguration(
        hubBaseURL: URL(string: "https://hub.example-club")!,
        selectedHubID: template.hubID,
        clientInstallID: "d4e5f60718293a4b5c6d7e8f901234ab",
        sessionBootID: "sessboot0000000000000000000001",
        oidc: OIDCConfiguration(
            issuer: URL(string: "https://auth.example-club/realms/mor")!,
            clientID: "arc-command-ios",
            redirectURI: URL(string: "com.mor.arccommand:/oauth")!
        )
    )
    let coordinator = ArcSessionCoordinator(
        configuration: config,
        store: store,
        directoryStore: directoryStore,
        discovery: discovery,
        signaling: clientTransport,
        now: { contractInstant },
        scheduleDelay: { _ in },
        signalingHandshakeTimeoutSeconds: 0.25,
        automaticTransmitRenewals: false,
        deferTransmitLeaseExpiryToManualEvaluation: true
    )

    hub.labLeaseRenewalConfirming = coordinator
    try await LabSignalingTestPump.connectSession(
        hub: hub,
        coordinator: coordinator,
        store: store,
        directoryStore: directoryStore,
        now: contractInstant
    )

    try await coordinator.requestPTT(
        channelID: "site_27175.main",
        idempotencyKey: "ptt-hold-key-reconnect",
        wireNonce: "nonce_reconnect_01"
    )
    try await LabSignalingTestPump.pumpUntil(hub: hub, coordinator: coordinator, now: contractInstant) {
        store.snapshot.ptt != .idle
    }
    #expect(store.snapshot.ptt != .idle)

    let affinity = store.snapshot.sessionAffinityID

    try await LabSignalingTestPump.reconnectSession(
        hub: hub,
        coordinator: coordinator,
        store: store,
        directoryStore: directoryStore,
        sessionAffinityHint: affinity,
        now: contractInstant
    )

    #expect(store.snapshot.ptt == .idle)
    #expect(coordinator.configuration.sessionAffinityHint == affinity)
}

private func loadFixture(_ name: String) throws -> Data {
    let base = name.replacingOccurrences(of: ".json", with: "")
    guard let url = Bundle.module.url(forResource: base, withExtension: "json", subdirectory: "Fixtures") else {
        throw NSError(domain: "ArcCommandSDKTests", code: 1)
    }
    return try Data(contentsOf: url)
}

private actor ScriptedHandshakeTransport: ArcSignalingTransport {
    private let template: HubWelcome
    private(set) var readCount = 0
    private var inbound: [Data] = []
    private var blockReceive = false
    private var releaseWaiters: [CheckedContinuation<Void, Never>] = []

    init(template: HubWelcome) {
        self.template = template
    }

    func connect(url: URL, options: ArcSignalingConnectOptions) async throws {
        _ = url
        _ = options
    }

    func disconnect() async { inbound.removeAll() }

    func labReleaseBlockedReceive() {
        let waiters = releaseWaiters
        releaseWaiters.removeAll()
        blockReceive = false
        for waiter in waiters {
            waiter.resume()
        }
    }

    func labArmReceiveBlock() {
        blockReceive = true
    }

    func labAbortBlockedReceive() {
        let waiters = releaseWaiters
        releaseWaiters.removeAll()
        blockReceive = false
        inbound.removeAll()
        for waiter in waiters {
            waiter.resume()
        }
    }

    func send(_ data: Data) async throws {
        guard case .clientHello(let hello) = try ArcCommandMessageCodec.parse(data: data) else { return }
        var welcome = template
        welcome.header.requestID = hello.header.messageID
        inbound.append(try ArcCommandMessageCodec.encode(.hubWelcome(welcome)))
        var header = welcome.header
        header.requestID = hello.header.messageID
        inbound.append(try ArcCommandMessageCodec.encode(.sessionLeaseGrant(SessionLeaseGrant(
            kind: SessionLeaseGrant.kind,
            header: header,
            leaseToken: "valid-session-token-0001",
            expiresAt: welcome.header.emittedAt.addingTimeInterval(300),
            scopes: [.directoryRead, .pttRequest],
            renewable: true,
            heartbeatIntervalSeconds: 2,
            sessionLeaseWallSeconds: 300
        ))))
    }

    func receive() async throws -> Data {
        readCount += 1
        while blockReceive {
            await withCheckedContinuation { releaseWaiters.append($0) }
        }
        guard !inbound.isEmpty else { throw ArcSessionError.transportTimeout }
        return inbound.removeFirst()
    }
}

private actor NeverReturningReceiveTransport: ArcSignalingTransport {
    private(set) var readCount = 0

    func connect(url: URL, options: ArcSignalingConnectOptions) async throws {}
    func disconnect() async {}
    func send(_ data: Data) async throws { _ = data }

    func receive() async throws -> Data {
        readCount += 1
        try await Task.sleep(for: .seconds(3600))
        throw ArcSessionError.transportTimeout
    }
}

/// Parks `receive()` on an uncancellable continuation (ignores task cancellation).
private actor UncancellableReceiveTransport: ArcSignalingTransport {
    private let template: HubWelcome
    private let parkFirstReceive: Bool
    private let queueHandshakeRepliesOnHello: Bool
    private(set) var readCount = 0
    private var inbound: [Data] = []
    private var parkNextReceive = false
    private var parked: CheckedContinuation<Data, Error>?

    init(
        template: HubWelcome,
        parkFirstReceive: Bool = false,
        queueHandshakeRepliesOnHello: Bool = true
    ) {
        self.template = template
        self.parkFirstReceive = parkFirstReceive
        self.queueHandshakeRepliesOnHello = queueHandshakeRepliesOnHello
        self.parkNextReceive = parkFirstReceive
    }

    func connect(url: URL, options: ArcSignalingConnectOptions) async throws {
        _ = url
        _ = options
    }

    func disconnect() async {
        inbound.removeAll()
        parkNextReceive = false
        if let parked {
            self.parked = nil
            parked.resume(throwing: ArcSessionError.transportTimeout)
        }
    }

    func send(_ data: Data) async throws {
        guard queueHandshakeRepliesOnHello else { return }
        guard case .clientHello(let hello) = try ArcCommandMessageCodec.parse(data: data) else { return }
        var welcome = template
        welcome.header.requestID = hello.header.messageID
        inbound.append(try ArcCommandMessageCodec.encode(.hubWelcome(welcome)))
        var header = welcome.header
        header.requestID = hello.header.messageID
        inbound.append(try ArcCommandMessageCodec.encode(.sessionLeaseGrant(SessionLeaseGrant(
            kind: SessionLeaseGrant.kind,
            header: header,
            leaseToken: "valid-session-token-0001",
            expiresAt: welcome.header.emittedAt.addingTimeInterval(300),
            scopes: [.directoryRead, .pttRequest],
            renewable: true,
            heartbeatIntervalSeconds: 2,
            sessionLeaseWallSeconds: 300
        ))))
        deliverToParkedIfPossible()
    }

    func receive() async throws -> Data {
        readCount += 1
        if !parkNextReceive, !inbound.isEmpty {
            return inbound.removeFirst()
        }
        parkNextReceive = false
        return try await withCheckedThrowingContinuation { continuation in
            parked = continuation
        }
    }

    func labReleaseParkedReceive() {
        deliverToParkedIfPossible()
    }

    func labAbortParkedReceive() {
        if let parked {
            self.parked = nil
            parked.resume(throwing: ArcSessionError.transportTimeout)
        }
    }

    private func deliverToParkedIfPossible() {
        guard let parked, !inbound.isEmpty else { return }
        self.parked = nil
        parked.resume(returning: inbound.removeFirst())
    }
}

@Test(.timeLimit(.minutes(1)))
@MainActor
func genericScriptedTransportHandshakeConsumesMatchingReplies() async throws {
    let data = try loadFixture("arc_command_hub_welcome.json")
    guard case .hubWelcome(let template) = try ArcCommandMessageCodec.parse(data: data) else { return }
    let store = ArcSessionStateStore()
    let transport = ScriptedHandshakeTransport(template: template)
    let coordinator = ArcSessionCoordinator(
        configuration: ArcSessionConfiguration(
            hubBaseURL: URL(string: "https://hub.example-club")!,
            selectedHubID: template.hubID,
            clientInstallID: "d4e5f60718293a4b5c6d7e8f901234ab",
            sessionBootID: "sessboot0000000000000000000001",
            oidc: OIDCConfiguration(
                issuer: URL(string: "https://auth.example-club/realms/mor")!,
                clientID: "arc-command-ios",
                redirectURI: URL(string: "com.mor.arccommand:/oauth")!
            )
        ),
        store: store,
        directoryStore: ArcDirectoryStore(),
        discovery: StaticDiscoveryClient(document: HubDiscoveryDocument(
            hubID: template.hubID,
            signalingURL: URL(string: "wss://hub.example-club/signaling")!,
            oidcIssuer: URL(string: "https://auth.example-club/realms/mor")!
        )),
        signaling: transport,
        now: { ArcCommandDates.parse("2026-12-14T20:01:00Z")! },
        scheduleDelay: { interval in
            await handshakeWallSleep(seconds: interval)
        },
        signalingHandshakeTimeoutSeconds: 0.5
    )
    try await coordinator.connect()
    let reads = await transport.readCount
    #expect(reads >= 2)
    #expect(store.snapshot.phase == .active)
    #expect(store.snapshot.sessionLeaseToken == "valid-session-token-0001")
    await coordinator.disconnect()
}

@Test(.timeLimit(.minutes(1)))
@MainActor
func genericTransportReceiveNeverReturnsHitsHandshakeTimeout() async throws {
    let data = try loadFixture("arc_command_hub_welcome.json")
    guard case .hubWelcome(let template) = try ArcCommandMessageCodec.parse(data: data) else { return }
    let store = ArcSessionStateStore()
    let transport = NeverReturningReceiveTransport()
    let coordinator = ArcSessionCoordinator(
        configuration: ArcSessionConfiguration(
            hubBaseURL: URL(string: "https://hub.example-club")!,
            selectedHubID: template.hubID,
            clientInstallID: "d4e5f60718293a4b5c6d7e8f901234ab",
            sessionBootID: "sessboot0000000000000000000002",
            oidc: OIDCConfiguration(
                issuer: URL(string: "https://auth.example-club/realms/mor")!,
                clientID: "arc-command-ios",
                redirectURI: URL(string: "com.mor.arccommand:/oauth")!
            )
        ),
        store: store,
        directoryStore: ArcDirectoryStore(),
        discovery: StaticDiscoveryClient(document: HubDiscoveryDocument(
            hubID: template.hubID,
            signalingURL: URL(string: "wss://hub.example-club/signaling")!,
            oidcIssuer: URL(string: "https://auth.example-club/realms/mor")!
        )),
        signaling: transport,
        now: { ArcCommandDates.parse("2026-12-14T20:01:00Z")! },
        scheduleDelay: { interval in
            await handshakeWallSleep(seconds: interval)
        },
        signalingHandshakeTimeoutSeconds: 0.08
    )
    do {
        try await coordinator.connect()
        Issue.record("expected handshake timeout")
    } catch ArcSessionError.signalingHandshakeFailed(let code) {
        #expect(code == "handshake.timeout")
    } catch {
        Issue.record("unexpected \(error)")
    }
    let reads = await transport.readCount
    #expect(reads >= 1)
}

@Test(.timeLimit(.minutes(1)))
@MainActor
func uncancellableReceiveTransportHandshakeTimesOutWithinWallBudget() async throws {
    let data = try loadFixture("arc_command_hub_welcome.json")
    guard case .hubWelcome(let template) = try ArcCommandMessageCodec.parse(data: data) else { return }
    let store = ArcSessionStateStore()
    let transport = UncancellableReceiveTransport(
        template: template,
        queueHandshakeRepliesOnHello: false
    )
    defer { Task { await transport.labAbortParkedReceive() } }
    let coordinator = ArcSessionCoordinator(
        configuration: ArcSessionConfiguration(
            hubBaseURL: URL(string: "https://hub.example-club")!,
            selectedHubID: template.hubID,
            clientInstallID: "d4e5f60718293a4b5c6d7e8f901234ab",
            sessionBootID: "sessboot0000000000000000000004",
            oidc: OIDCConfiguration(
                issuer: URL(string: "https://auth.example-club/realms/mor")!,
                clientID: "arc-command-ios",
                redirectURI: URL(string: "com.mor.arccommand:/oauth")!
            )
        ),
        store: store,
        directoryStore: ArcDirectoryStore(),
        discovery: StaticDiscoveryClient(document: HubDiscoveryDocument(
            hubID: template.hubID,
            signalingURL: URL(string: "wss://hub.example-club/signaling")!,
            oidcIssuer: URL(string: "https://auth.example-club/realms/mor")!
        )),
        signaling: transport,
        now: { ArcCommandDates.parse("2026-12-14T20:01:00Z")! },
        scheduleDelay: { interval in
            await handshakeWallSleep(seconds: interval)
        },
        signalingHandshakeTimeoutSeconds: 0.08
    )
    let started = Date()
    do {
        try await coordinator.connect()
        Issue.record("expected handshake timeout")
    } catch ArcSessionError.signalingHandshakeFailed(let code) {
        #expect(code == "handshake.timeout")
    } catch {
        Issue.record("unexpected \(error)")
    }
    let elapsed = Date().timeIntervalSince(started)
    #expect(elapsed < 2.0)
    let reads = await transport.readCount
    #expect(reads == 1)
}

@Test(.timeLimit(.minutes(1)))
@MainActor
func lateParkedReceiveFromAbandonedReadIsStashedForSameHandshakeAttempt() async throws {
    let data = try loadFixture("arc_command_hub_welcome.json")
    guard case .hubWelcome(let template) = try ArcCommandMessageCodec.parse(data: data) else { return }
    let store = ArcSessionStateStore()
    let transport = UncancellableReceiveTransport(template: template, parkFirstReceive: true)
    defer { Task { await transport.labAbortParkedReceive() } }
    let coordinator = ArcSessionCoordinator(
        configuration: ArcSessionConfiguration(
            hubBaseURL: URL(string: "https://hub.example-club")!,
            selectedHubID: template.hubID,
            clientInstallID: "d4e5f60718293a4b5c6d7e8f901234ab",
            sessionBootID: "sessboot0000000000000000000005",
            oidc: OIDCConfiguration(
                issuer: URL(string: "https://auth.example-club/realms/mor")!,
                clientID: "arc-command-ios",
                redirectURI: URL(string: "com.mor.arccommand:/oauth")!
            )
        ),
        store: store,
        directoryStore: ArcDirectoryStore(),
        discovery: StaticDiscoveryClient(document: HubDiscoveryDocument(
            hubID: template.hubID,
            signalingURL: URL(string: "wss://hub.example-club/signaling")!,
            oidcIssuer: URL(string: "https://auth.example-club/realms/mor")!
        )),
        signaling: transport,
        now: { ArcCommandDates.parse("2026-12-14T20:01:00Z")! },
        scheduleDelay: { interval in
            await handshakeWallSleep(seconds: interval)
        },
        signalingHandshakeTimeoutSeconds: 2.0
    )
    async let connected: Void = coordinator.connect()
    try await handshakeWallSleep(seconds: 0.12)
    await transport.labReleaseParkedReceive()
    try await connected
    #expect(store.snapshot.phase == .active)
    #expect(store.snapshot.sessionLeaseToken == "valid-session-token-0001")
    let reads = await transport.readCount
    #expect(reads >= 2)
}

@Test(.timeLimit(.minutes(1)))
@MainActor
func staleHandshakeAttemptDoesNotReleaseNewerIngressOwnership() async throws {
    let data = try loadFixture("arc_command_hub_welcome.json")
    guard case .hubWelcome(let template) = try ArcCommandMessageCodec.parse(data: data) else { return }
    let store = ArcSessionStateStore()
    let transport = InMemorySignalingTransport(
        link: MockArcCommandHub(
            welcomeTemplate: template,
            sessionGrantScopes: [.directoryRead, .pttRequest]
        ).link,
        role: .client
    )
    let coordinator = ArcSessionCoordinator(
        configuration: ArcSessionConfiguration(
            hubBaseURL: URL(string: "https://hub.example-club")!,
            selectedHubID: template.hubID,
            clientInstallID: "d4e5f60718293a4b5c6d7e8f901234ab",
            sessionBootID: "sessboot0000000000000000000003",
            oidc: OIDCConfiguration(
                issuer: URL(string: "https://auth.example-club/realms/mor")!,
                clientID: "arc-command-ios",
                redirectURI: URL(string: "com.mor.arccommand:/oauth")!
            )
        ),
        store: store,
        directoryStore: ArcDirectoryStore(),
        discovery: StaticDiscoveryClient(document: HubDiscoveryDocument(
            hubID: template.hubID,
            signalingURL: URL(string: "wss://hub.example-club/signaling")!,
            oidcIssuer: URL(string: "https://auth.example-club/realms/mor")!
        )),
        signaling: transport
    )
    let firstAttempt = coordinator.labBeginSignalingHandshakeAttemptForTest()
    let secondAttempt = coordinator.labBeginSignalingHandshakeAttemptForTest()
    #expect(coordinator.testHandshakeIngressOwnerAttemptID == secondAttempt)
    #expect(coordinator.testSignalingHandshakeIngressActive)
    coordinator.labEndSignalingHandshakeAttemptForTest(firstAttempt)
    #expect(coordinator.testHandshakeIngressOwnerAttemptID == secondAttempt)
    #expect(coordinator.testSignalingHandshakeIngressActive)
    coordinator.labEndSignalingHandshakeAttemptForTest(secondAttempt)
    #expect(coordinator.testHandshakeIngressOwnerAttemptID == 0)
    #expect(coordinator.testSignalingHandshakeIngressActive == false)
}

private func handshakeWallSleep(seconds: TimeInterval) async {
    guard seconds > 0 else { return }
    try? await Task.sleep(nanoseconds: UInt64(seconds * 1_000_000_000))
}

private actor FreshSocketPerConnectTransport: ArcSignalingTransport {
    let template: HubWelcome
    var first: ScriptedHandshakeTransport?
    var current: ScriptedHandshakeTransport?

    init(template: HubWelcome) { self.template = template }

    func connect(url: URL, options: ArcSignalingConnectOptions) async throws {
        let newSocket = ScriptedHandshakeTransport(template: template)
        if first == nil {
            first = newSocket
            await newSocket.labArmReceiveBlock()
        }
        current = newSocket
        try await newSocket.connect(url: url, options: options)
    }

    func disconnect() async {
        let old = current
        current = nil
        await old?.disconnect()
    }

    func send(_ data: Data) async throws { try await current?.send(data) }

    func receive() async throws -> Data {
        guard let socket = current else { throw ArcSessionError.transportTimeout }
        return try await socket.receive()
    }

    func firstReadCount() async -> Int { await first?.readCount ?? 0 }
    func currentReadCount() async -> Int { await current?.readCount ?? 0 }
    func releaseFirstSocketBlockedReceive() async { await first?.labReleaseBlockedReceive() }
    func abortFirstSocketBlockedReceive() async { await first?.labAbortBlockedReceive() }
}

@Test(.timeLimit(.minutes(1)))
@MainActor
func freshConnectionUnaffectedByRetiredParkedReceive() async throws {
    let data = try loadFixture("arc_command_hub_welcome.json")
    guard case .hubWelcome(let template) = try ArcCommandMessageCodec.parse(data: data) else { return }
    let store = ArcSessionStateStore()
    let transport = FreshSocketPerConnectTransport(template: template)
    let coordinator = ArcSessionCoordinator(
        configuration: ArcSessionConfiguration(
            hubBaseURL: URL(string: "https://hub.example-club")!,
            selectedHubID: template.hubID,
            clientInstallID: "d4e5f60718293a4b5c6d7e8f901234ab",
            sessionBootID: "sessboot0000000000000000000006",
            oidc: OIDCConfiguration(
                issuer: URL(string: "https://auth.example-club/realms/mor")!,
                clientID: "arc-command-ios",
                redirectURI: URL(string: "com.mor.arccommand:/oauth")!
            )
        ),
        store: store,
        directoryStore: ArcDirectoryStore(),
        discovery: StaticDiscoveryClient(document: HubDiscoveryDocument(
            hubID: template.hubID,
            signalingURL: URL(string: "wss://hub.example-club/signaling")!,
            oidcIssuer: URL(string: "https://auth.example-club/realms/mor")!
        )),
        signaling: transport,
        now: { ArcCommandDates.parse("2026-12-14T20:01:00Z")! },
        scheduleDelay: { interval in
            await handshakeWallSleep(seconds: interval)
        },
        signalingHandshakeTimeoutSeconds: 0.5
    )
    let oldAttempt = Task { try await coordinator.connect() }
    for _ in 0..<80 {
        if await transport.firstReadCount() == 1 { break }
        try await Task.sleep(for: .milliseconds(2))
    }
    #expect(await transport.firstReadCount() == 1)
    await coordinator.disconnect()
    try await coordinator.connect()
    #expect(await transport.currentReadCount() == 2)
    #expect(store.snapshot.phase == .active)
    let tokenBeforeLate = store.snapshot.sessionLeaseToken
    await transport.releaseFirstSocketBlockedReceive()
    _ = await oldAttempt.result
    #expect(store.snapshot.phase == .active)
    #expect(store.snapshot.sessionLeaseToken == tokenBeforeLate)
    await coordinator.disconnect()
}

@Test(.timeLimit(.minutes(1)))
@MainActor
func retiredLateReceiveErrorDoesNotPoisonActiveConnection() async throws {
    let data = try loadFixture("arc_command_hub_welcome.json")
    guard case .hubWelcome(let template) = try ArcCommandMessageCodec.parse(data: data) else { return }
    let store = ArcSessionStateStore()
    let transport = FreshSocketPerConnectTransport(template: template)
    let coordinator = ArcSessionCoordinator(
        configuration: ArcSessionConfiguration(
            hubBaseURL: URL(string: "https://hub.example-club")!,
            selectedHubID: template.hubID,
            clientInstallID: "d4e5f60718293a4b5c6d7e8f901234ab",
            sessionBootID: "sessboot0000000000000000000007",
            oidc: OIDCConfiguration(
                issuer: URL(string: "https://auth.example-club/realms/mor")!,
                clientID: "arc-command-ios",
                redirectURI: URL(string: "com.mor.arccommand:/oauth")!
            )
        ),
        store: store,
        directoryStore: ArcDirectoryStore(),
        discovery: StaticDiscoveryClient(document: HubDiscoveryDocument(
            hubID: template.hubID,
            signalingURL: URL(string: "wss://hub.example-club/signaling")!,
            oidcIssuer: URL(string: "https://auth.example-club/realms/mor")!
        )),
        signaling: transport,
        now: { ArcCommandDates.parse("2026-12-14T20:01:00Z")! },
        scheduleDelay: { interval in
            await handshakeWallSleep(seconds: interval)
        },
        signalingHandshakeTimeoutSeconds: 0.5
    )
    let oldAttempt = Task { try await coordinator.connect() }
    for _ in 0..<80 {
        if await transport.firstReadCount() == 1 { break }
        try await Task.sleep(for: .milliseconds(2))
    }
    await coordinator.disconnect()
    try await coordinator.connect()
    #expect(store.snapshot.phase == .active)
    let tokenBeforeLate = store.snapshot.sessionLeaseToken
    await transport.abortFirstSocketBlockedReceive()
    _ = await oldAttempt.result
    #expect(store.snapshot.phase == .active)
    #expect(store.snapshot.sessionLeaseToken == tokenBeforeLate)
    await coordinator.disconnect()
}

private actor RecycleGateTransport: ArcSignalingTransport {
    let inner: ScriptedHandshakeTransport
    var disconnectCalls = 0
    var parked: CheckedContinuation<Void, Never>?
    var observers: [CheckedContinuation<Void, Never>] = []

    init(template: HubWelcome) { inner = ScriptedHandshakeTransport(template: template) }

    func connect(url: URL, options: ArcSignalingConnectOptions) async throws {
        try await inner.connect(url: url, options: options)
    }

    func disconnect() async {
        disconnectCalls += 1
        if disconnectCalls == 1 {
            await withCheckedContinuation { continuation in
                parked = continuation
                for waiter in observers { waiter.resume() }
                observers.removeAll()
            }
        }
        await inner.disconnect()
    }

    func waitUntilRecycleParks() async {
        if parked != nil { return }
        await withCheckedContinuation { observers.append($0) }
    }

    func resumeRecycle() {
        let waiter = parked
        parked = nil
        waiter?.resume()
    }

    func send(_ data: Data) async throws { try await inner.send(data) }
    func receive() async throws -> Data { try await inner.receive() }
}

@Test(.timeLimit(.minutes(1)))
@MainActor
func disconnectDuringRecycleDoesNotReconnect() async throws {
    let data = try loadFixture("arc_command_hub_welcome.json")
    guard case .hubWelcome(let template) = try ArcCommandMessageCodec.parse(data: data) else { return }
    let store = ArcSessionStateStore()
    let transport = RecycleGateTransport(template: template)
    let coordinator = ArcSessionCoordinator(
        configuration: ArcSessionConfiguration(
            hubBaseURL: URL(string: "https://hub.example-club")!,
            selectedHubID: template.hubID,
            clientInstallID: "d4e5f60718293a4b5c6d7e8f901234ab",
            sessionBootID: "sessboot0000000000000000000008",
            oidc: OIDCConfiguration(
                issuer: URL(string: "https://auth.example-club/realms/mor")!,
                clientID: "arc-command-ios",
                redirectURI: URL(string: "com.mor.arccommand:/oauth")!
            )
        ),
        store: store,
        directoryStore: ArcDirectoryStore(),
        discovery: StaticDiscoveryClient(document: HubDiscoveryDocument(
            hubID: template.hubID,
            signalingURL: URL(string: "wss://hub.example-club/signaling")!,
            oidcIssuer: URL(string: "https://auth.example-club/realms/mor")!
        )),
        signaling: transport,
        now: { ArcCommandDates.parse("2026-12-14T20:01:00Z")! },
        scheduleDelay: { interval in
            await handshakeWallSleep(seconds: interval)
        },
        signalingHandshakeTimeoutSeconds: 0.5
    )
    let connecting = Task { try await coordinator.connect() }
    await transport.waitUntilRecycleParks()
    await coordinator.disconnect()
    #expect(store.snapshot.phase == .disconnected)
    await transport.resumeRecycle()
    let result = await connecting.result
    if case .success = result { Issue.record("Superseded connect returned success") }
    #expect(store.snapshot.phase == .disconnected)
    #expect(store.snapshot.sessionLeaseToken == nil)
    await coordinator.disconnect()
}