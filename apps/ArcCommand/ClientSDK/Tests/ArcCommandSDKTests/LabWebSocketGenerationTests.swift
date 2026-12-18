import Foundation
import Testing
@testable import ArcCommandSDK

private final class RemoteClosingBufferedTransport: ArcSignalingBufferedTransport, @unchecked Sendable {
    private var connectionGeneration: UInt64 = 0
    private var readerStoppedGenerations: Set<UInt64> = []
    private(set) var disconnectCalls = 0
    private var queued: [Data] = []

    func connect(url: URL, options: ArcSignalingConnectOptions) async throws {
        _ = url
        _ = options
        connectionGeneration &+= 1
        readerStoppedGenerations.removeAll()
    }

    func send(_ data: Data) async throws {
        _ = data
    }

    func receive() async throws -> Data {
        let pinnedGeneration = connectionGeneration
        for _ in 0..<100 {
            if readerStoppedGenerations.contains(pinnedGeneration) {
                throw ArcSignalingTransportError.readerStopped(connectionGeneration: pinnedGeneration)
            }
            if connectionGeneration != pinnedGeneration {
                throw ArcSignalingTransportError.signalingReceiveSuperseded(connectionGeneration: pinnedGeneration)
            }
            if let next = queued.first {
                queued.removeFirst()
                return next
            }
            try await Task.sleep(for: .milliseconds(5))
        }
        throw ArcSessionError.transportTimeout
    }

    func disconnect() async {
        disconnectCalls += 1
        connectionGeneration &+= 1
        readerStoppedGenerations.removeAll()
        queued.removeAll()
    }

    func disconnectConnection(generation: UInt64) async {
        guard connectionGeneration == generation else { return }
        await disconnect()
    }

    func connectionGeneration() async -> UInt64 {
        connectionGeneration
    }

    func receiveNonblocking() async -> Data? {
        await receiveNonblocking(forConnectionGeneration: connectionGeneration)
    }

    func receiveNonblocking(forConnectionGeneration generation: UInt64) async -> Data? {
        guard connectionGeneration == generation, !queued.isEmpty else { return nil }
        return queued.removeFirst()
    }

    func readerStoppedForActiveGeneration() async -> Bool {
        await readerStopped(forConnectionGeneration: connectionGeneration)
    }

    func readerStopped(forConnectionGeneration generation: UInt64) async -> Bool {
        readerStoppedGenerations.contains(generation)
    }

    func simulateRemoteClose() {
        readerStoppedGenerations.insert(connectionGeneration)
    }
}

private actor FailSafeCheckpointGate {
    private var continuation: CheckedContinuation<Void, Never>?
    private(set) var entered = false

    func checkpoint() async {
        entered = true
        await withCheckedContinuation { continuation = $0 }
    }

    func resume() {
        continuation?.resume()
        continuation = nil
    }

    func waitUntilEntered() async {
        while !entered {
            await Task.yield()
        }
    }
}

@Test(.timeLimit(.minutes(1)))
@MainActor
func remoteSignalingClosureSurfacesAfterGrantInsteadOfSilentTimeout() async throws {
    let transport = RemoteClosingBufferedTransport()
    let store = ArcSessionStateStore()
    let directory = ArcDirectoryStore()
    let issuer = URL(string: "https://auth.lab.mor/realms/arc")!
    let signaling = URL(string: "ws://127.0.0.1:9281/signaling")!
    let coordinator = ArcSessionCoordinator(
        configuration: ArcSessionConfiguration(
            hubBaseURL: URL(string: "http://127.0.0.1:9281")!,
            selectedHubID: "hub_dispatch_1",
            clientInstallID: "install",
            sessionBootID: "boot-remote-close",
            oidc: OIDCConfiguration(
                issuer: issuer,
                clientID: "arc",
                redirectURI: URL(string: "com.mor.arccommand:/oauth")!
            ),
            resourceAudience: "hub://hub_dispatch_1"
        ),
        store: store,
        directoryStore: directory,
        discovery: StaticDiscoveryClient(
            document: HubDiscoveryDocument(
                hubID: "hub_dispatch_1",
                signalingURL: signaling,
                oidcIssuer: issuer,
                resourceAudience: "hub://hub_dispatch_1"
            )
        ),
        signaling: transport,
        auth: LabOIDCAuthClient(accessToken: "lab-token", operatorSubject: "operator_gear"),
        automaticTransmitRenewals: false,
        deferTransmitLeaseExpiryToManualEvaluation: true
    )
    await store.apply {
        $0.phase = .active
        $0.sessionLeaseToken = "tok"
        $0.ptt = .granted(grantID: "grant-remote-close", expiresAt: Date(timeIntervalSince1970: 1_800_000_000))
    }
    coordinator.labBindActiveSignalingSessionForTest()
    transport.simulateRemoteClose()
    do {
        try await coordinator.ingestInbound()
        Issue.record("expected readerStopped after remote close")
    } catch ArcSignalingTransportError.readerStopped {
        #expect(await store.snapshot.ptt == .idle)
        #expect(await store.snapshot.phase == .disconnected)
        #expect(await store.snapshot.sessionLeaseToken == nil)
    }
    try await coordinator.drainAvailableInbound()
    #expect(await store.snapshot.phase == .disconnected)
}

@Test(.timeLimit(.minutes(1)))
@MainActor
func instrumentedWrapperForwardsReaderStoppedFromInner() async throws {
    let inner = RemoteClosingBufferedTransport()
    let collector = ArcDiagnosticsCollector()
    let wrapped = LabInstrumentedSignalingTransport(inner: inner, collector: collector)
    #expect(await wrapped.readerStoppedForActiveGeneration() == false)
    inner.simulateRemoteClose()
    #expect(await wrapped.readerStoppedForActiveGeneration() == true)
    let store = ArcSessionStateStore()
    let coordinator = ArcSessionCoordinator(
        configuration: ArcSessionConfiguration(
            hubBaseURL: URL(string: "http://127.0.0.1:9281")!,
            selectedHubID: "hub_dispatch_1",
            clientInstallID: "install",
            sessionBootID: "boot-instrumented-close",
            oidc: OIDCConfiguration(
                issuer: URL(string: "https://auth.lab.mor/realms/arc")!,
                clientID: "arc",
                redirectURI: URL(string: "com.mor.arccommand:/oauth")!
            ),
            resourceAudience: "hub://hub_dispatch_1"
        ),
        store: store,
        directoryStore: ArcDirectoryStore(),
        discovery: StaticDiscoveryClient(
            document: HubDiscoveryDocument(
                hubID: "hub_dispatch_1",
                signalingURL: URL(string: "ws://127.0.0.1:9281/signaling")!,
                oidcIssuer: URL(string: "https://auth.lab.mor/realms/arc")!,
                resourceAudience: "hub://hub_dispatch_1"
            )
        ),
        signaling: wrapped,
        auth: LabOIDCAuthClient(accessToken: "lab-token", operatorSubject: "operator_gear"),
        automaticTransmitRenewals: false,
        deferTransmitLeaseExpiryToManualEvaluation: true
    )
    await store.apply {
        $0.phase = .active
        $0.sessionLeaseToken = "tok"
        $0.ptt = .granted(grantID: "grant-wrap", expiresAt: Date(timeIntervalSince1970: 1_800_000_000))
    }
    coordinator.labBindActiveSignalingSessionForTest()
    do {
        try await coordinator.drainAvailableInbound()
        Issue.record("expected readerStopped through instrumented wrapper")
    } catch ArcSignalingTransportError.readerStopped {
        #expect(await store.snapshot.ptt == .idle)
        #expect(await store.snapshot.phase == .disconnected)
    }
}

@Test(.timeLimit(.minutes(1)))
@MainActor
func staleReaderStopFailSafeDoesNotDisconnectReconnectedSession() async throws {
    let transport = RemoteClosingBufferedTransport()
    let gate = FailSafeCheckpointGate()
    let store = ArcSessionStateStore()
    let coordinator = ArcSessionCoordinator(
        configuration: ArcSessionConfiguration(
            hubBaseURL: URL(string: "http://127.0.0.1:9281")!,
            selectedHubID: "hub_dispatch_1",
            clientInstallID: "install",
            sessionBootID: "boot-stale-close",
            oidc: OIDCConfiguration(
                issuer: URL(string: "https://auth.lab.mor/realms/arc")!,
                clientID: "arc",
                redirectURI: URL(string: "com.mor.arccommand:/oauth")!
            ),
            resourceAudience: "hub://hub_dispatch_1"
        ),
        store: store,
        directoryStore: ArcDirectoryStore(),
        discovery: StaticDiscoveryClient(
            document: HubDiscoveryDocument(
                hubID: "hub_dispatch_1",
                signalingURL: URL(string: "ws://127.0.0.1:9281/signaling")!,
                oidcIssuer: URL(string: "https://auth.lab.mor/realms/arc")!,
                resourceAudience: "hub://hub_dispatch_1"
            )
        ),
        signaling: transport,
        auth: LabOIDCAuthClient(accessToken: "lab-token", operatorSubject: "operator_gear"),
        automaticTransmitRenewals: false,
        deferTransmitLeaseExpiryToManualEvaluation: true
    )
    await store.apply {
        $0.phase = .active
        $0.sessionLeaseToken = "lease-before-close"
        $0.ptt = .idle
    }
    coordinator.labBindActiveSignalingSessionForTest()
    let stoppedGeneration = coordinator.labSignalingConnectionGenerationForTest
    coordinator.labReaderStoppedFailSafeCheckpoint = {
        await gate.checkpoint()
    }
    transport.simulateRemoteClose()
    let disconnectedCallsBefore = transport.disconnectCalls
    let ingestTask = Task {
        try await coordinator.ingestInbound()
    }
    await gate.waitUntilEntered()
    try await transport.connect(url: URL(string: "ws://127.0.0.1:2/signaling")!, options: .init())
    await store.apply {
        $0.phase = .active
        $0.sessionLeaseToken = "lease-after-reconnect"
        $0.ptt = .idle
    }
    await coordinator.labSimulateReconnectedSignalingSessionForTest()
    await gate.resume()
    _ = try? await ingestTask.value
    #expect(await store.snapshot.phase == .active)
    #expect(await store.snapshot.sessionLeaseToken == "lease-after-reconnect")
    #expect(transport.disconnectCalls == disconnectedCallsBefore)
    #expect(coordinator.labSignalingConnectionGenerationForTest > stoppedGeneration)
}