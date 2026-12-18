import Foundation
import Testing
@testable import ArcCommandSDK

private final class RemoteClosingBufferedTransport: ArcSignalingBufferedTransport, @unchecked Sendable {
    private var closed = false
    private var queued: [Data] = []

    func connect(url: URL, options: ArcSignalingConnectOptions) async throws {
        _ = url
        _ = options
    }

    func send(_ data: Data) async throws {
        _ = data
    }

    func receive() async throws -> Data {
        if closed { throw ArcSignalingTransportError.readerStopped }
        for _ in 0..<100 {
            if let next = queued.first {
                queued.removeFirst()
                return next
            }
            try await Task.sleep(for: .milliseconds(5))
        }
        throw ArcSessionError.transportTimeout
    }

    func disconnect() async {
        closed = false
        queued.removeAll()
    }

    func receiveNonblocking() async -> Data? {
        guard !closed, !queued.isEmpty else { return nil }
        return queued.removeFirst()
    }

    func readerStoppedForActiveGeneration() async -> Bool {
        closed
    }

    func simulateRemoteClose() {
        closed = true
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