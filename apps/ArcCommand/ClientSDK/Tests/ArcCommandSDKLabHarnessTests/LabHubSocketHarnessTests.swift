import Foundation
import Testing
@testable import ArcCommandSDK

@Suite(.serialized)
struct LabHubSocketHarnessSuite {
@Test(.timeLimit(.minutes(1)))
func labHubPttDeniedStaysIdleOnRestrictedLabToken() async throws {
    let harness = try loadRequiredLabHarness()
    let lane = harness.clearLoopback
    let policy = ArcSignalingConnectionPolicy(
        hubBaseURL: URL(string: lane.hubBaseURL)!,
        allowLoopbackClearWebSocket: true,
        syntheticTestCredentials: true
    )
    let transport = ArcWebSocketSignalingTransport(policy: policy)
    let (coordinator, store, directoryStore) = await makeLabCoordinator(
        harness: harness,
        lane: lane,
        accessToken: harness.pttDeniedAccessToken,
        transport: transport,
        operatorSubject: "operator_gear_ptt_deny"
    )
    try await coordinator.connect()
    try await pumpDirectory(coordinator: coordinator, directoryStore: directoryStore)
    try await coordinator.requestPTT(
        channelID: "site_27175.main",
        idempotencyKey: "ptt-deny-smoke-597",
        wireNonce: "nonce_deny_597"
    )
    try await pumpUntilPTTDenied(coordinator: coordinator, store: store)
    await coordinator.disconnect()
}

@Test(.timeLimit(.minutes(1)))
func labHubClearLoopbackHelloLeaseAndTxSmoke() async throws {
    let harness = try loadRequiredLabHarness()
    let lane = harness.clearLoopback
    let policy = ArcSignalingConnectionPolicy(
        hubBaseURL: URL(string: lane.hubBaseURL)!,
        allowLoopbackClearWebSocket: true,
        syntheticTestCredentials: true
    )
    let transport = ArcWebSocketSignalingTransport(policy: policy)
    let (coordinator, store, directoryStore) = await makeLabCoordinator(
        harness: harness,
        lane: lane,
        accessToken: harness.accessToken,
        transport: transport
    )

    try await coordinator.connect()
    #expect(await coordinator.labHasCompletedWelcomeHandshake())
    #expect(await store.snapshot.ptt == .idle)

    try await pumpDirectory(coordinator: coordinator, directoryStore: directoryStore)

    try await coordinator.requestPTT(
        channelID: "site_27175.main",
        idempotencyKey: "ptt-hold-clear-ws-smoke",
        wireNonce: "nonce_clear_ws_597"
    )
    try await pumpUntilPTTSettled(coordinator: coordinator, store: store, wantGranted: true)
    guard case .granted(let grantID, _) = await store.snapshot.ptt else {
        Issue.record("expected TX grant over clear loopback WS")
        return
    }

    try await coordinator.touchUpReleasePTT(grantID: grantID, wireNonce: "nonce_release_clear_597")
    try await pumpUntilPTTSettled(coordinator: coordinator, store: store, wantGranted: false)
    #expect(await store.snapshot.ptt == .idle)

    let affinity = await store.snapshot.sessionAffinityID
    try await coordinator.reconnect(sessionAffinityHint: affinity)
    #expect(await store.snapshot.ptt == .idle)
    #expect(await coordinator.labHasCompletedWelcomeHandshake())
    await coordinator.disconnect()
}

@Test(.timeLimit(.minutes(1)))
func labHubVerifiedWssHelloLeaseWithPinnedCertificate() async throws {
    let harness = try loadRequiredLabHarness()
    let lane = harness.verifiedWss
    let pin = Data(lane.hubCertificatePem.utf8)
    let policy = ArcSignalingConnectionPolicy(
        hubBaseURL: URL(string: lane.hubBaseURL)!,
        pinnedCAData: pin,
        allowLoopbackClearWebSocket: false,
        syntheticTestCredentials: false
    )
    let transport = ArcWebSocketSignalingTransport(policy: policy)
    try await transport.connect(
        url: URL(string: lane.signalingURL)!,
        options: ArcSignalingConnectOptions(
            bearerAuthorization: "Bearer \(harness.accessToken)",
            profileAuthorized: true
        )
    )
    try await transport.send(try loadClientHelloFixture())
    let welcome = try await transport.receive()
  #expect(String(decoding: welcome, as: UTF8.self).contains("hub.welcome"))
    let lease = try await transport.receive()
    #expect(String(decoding: lease, as: UTF8.self).contains("lease.granted"))
    await transport.disconnect()
}

@Test(.timeLimit(.minutes(1)))
func labHubVerifiedWssRejectsWrongCertificatePin() async throws {
    let harness = try loadRequiredLabHarness()
    let lane = harness.verifiedWss
    let wrongPin = Data(lane.wrongHubCertificatePem.utf8)
    let policy = ArcSignalingConnectionPolicy(
        hubBaseURL: URL(string: lane.hubBaseURL)!,
        pinnedCAData: wrongPin,
        allowLoopbackClearWebSocket: false,
        syntheticTestCredentials: false
    )
    let transport = ArcWebSocketSignalingTransport(policy: policy)
    do {
        try await transport.connect(
            url: URL(string: lane.signalingURL)!,
            options: ArcSignalingConnectOptions(
                bearerAuthorization: "Bearer \(harness.accessToken)",
                profileAuthorized: true
            )
        )
        try await transport.send(try loadClientHelloFixture())
        Issue.record("expected TLS failure with wrong certificate pin")
    } catch {
        #expect(Bool(true))
    }
    await transport.disconnect()
}

@Test(.timeLimit(.minutes(1)))
func labHubVerifiedWssRejectsHostnameMismatchWithMatchingPin() async throws {
    let harness = try loadRequiredLabHarness()
    let lane = harness.verifiedWssHostnameMismatch
    let pin = Data(lane.hubCertificatePem.utf8)
    let policy = ArcSignalingConnectionPolicy(
        hubBaseURL: URL(string: lane.hubBaseURL)!,
        pinnedCAData: pin,
        allowLoopbackClearWebSocket: false,
        syntheticTestCredentials: false
    )
    let transport = ArcWebSocketSignalingTransport(policy: policy)
    do {
        try await transport.connect(
            url: URL(string: lane.signalingURL)!,
            options: ArcSignalingConnectOptions(
                bearerAuthorization: "Bearer \(harness.accessToken)",
                profileAuthorized: true
            )
        )
        try await transport.send(try loadClientHelloFixture())
        Issue.record("expected TLS hostname verification failure")
    } catch {
        #expect(Bool(true))
    }
    await transport.disconnect()
}

@Test(.timeLimit(.minutes(1)))
func labHubDisconnectFailSafeClearsGrantWithoutRestore() async throws {
    let harness = try loadRequiredLabHarness()
    let lane = harness.clearLoopback
    let policy = ArcSignalingConnectionPolicy(
        hubBaseURL: URL(string: lane.hubBaseURL)!,
        allowLoopbackClearWebSocket: true,
        syntheticTestCredentials: true
    )
    let transport = ArcWebSocketSignalingTransport(policy: policy)
    let (coordinator, store, directoryStore) = await makeLabCoordinator(
        harness: harness,
        lane: lane,
        accessToken: harness.accessToken,
        transport: transport
    )
    try await coordinator.connect()
    try await pumpDirectory(coordinator: coordinator, directoryStore: directoryStore)
    try await coordinator.requestPTT(
        channelID: "site_27175.main",
        idempotencyKey: "ptt-disconnect-failsafe",
        wireNonce: "nonce_disconnect_597"
    )
    try await pumpUntilPTTSettled(coordinator: coordinator, store: store, wantGranted: true)
    guard case .granted = await store.snapshot.ptt else {
        Issue.record("expected grant before disconnect fail-safe check")
        return
    }
    await coordinator.disconnect()
    #expect(await store.snapshot.ptt == .idle)

    let transport2 = ArcWebSocketSignalingTransport(policy: policy)
    let reconnected = await makeLabCoordinator(
        harness: harness,
        lane: lane,
        accessToken: harness.accessToken,
        transport: transport2
    )
    try await reconnected.0.connect()
    #expect(await reconnected.1.snapshot.ptt == .idle)
    await reconnected.0.disconnect()
}

@Test(.timeLimit(.minutes(1)))
func productionSocketBoxAtomicDoubleReplaceKeepsReaderAttachedOnLiveLoopback() async throws {
    let harness = try loadRequiredLabHarness()
    let signalingURL = try #require(URL(string: harness.clearLoopback.signalingURL))
    let session = URLSession(configuration: .ephemeral)
    defer { session.invalidateAndCancel() }
    func loopbackTask() -> URLSessionWebSocketTask {
        var request = URLRequest(url: signalingURL)
        request.setValue("Bearer \(harness.accessToken)", forHTTPHeaderField: "Authorization")
        return session.webSocketTask(with: request)
    }
    let socket = SocketBox()
    let firstGeneration = await socket.replaceAndStartReader(task: loopbackTask())
    let secondGeneration = await socket.replaceAndStartReader(task: loopbackTask())
    #expect(secondGeneration == firstGeneration + 1)
    try await Task.sleep(for: .milliseconds(75))
    #expect(await socket.lab_readerAttachedToCurrentGeneration())
    await socket.shutdown()
}

@Test(.timeLimit(.minutes(1)))
func labHubClearLoopbackRapidReplaceStillReceives() async throws {
    let harness = try loadRequiredLabHarness()
    let lane = harness.clearLoopback
    let policy = ArcSignalingConnectionPolicy(
        hubBaseURL: URL(string: lane.hubBaseURL)!,
        allowLoopbackClearWebSocket: true,
        syntheticTestCredentials: true
    )
    let transport = ArcWebSocketSignalingTransport(policy: policy)
    let url = try #require(URL(string: lane.signalingURL))
    let options = ArcSignalingConnectOptions(
        bearerAuthorization: "Bearer \(harness.accessToken)",
        profileAuthorized: true
    )
    try await transport.connect(url: url, options: options)
    try await transport.connect(url: url, options: options)
    try await transport.send(try loadClientHelloFixture())
    let welcome = try await transport.receive()
    #expect(String(decoding: welcome, as: UTF8.self).contains("hub.welcome"))
    await transport.disconnect()
}

@Test(.timeLimit(.minutes(1)))
func labHubVerifiedWssHubCloseFailSafeReconnects() async throws {
    let harness = try loadRequiredLabHarness()
    let lane = harness.verifiedWss
    let pin = Data(lane.hubCertificatePem.utf8)
    let policy = ArcSignalingConnectionPolicy(
        hubBaseURL: URL(string: lane.hubBaseURL)!,
        pinnedCAData: pin,
        allowLoopbackClearWebSocket: false,
        syntheticTestCredentials: false
    )
    let transport = ArcWebSocketSignalingTransport(policy: policy)
    let laneShim = LabHarnessClearLoopback(
        hubBaseURL: lane.hubBaseURL,
        signalingURL: lane.signalingURL
    )
    let (coordinator, store, directoryStore) = await makeLabCoordinator(
        harness: harness,
        lane: laneShim,
        accessToken: harness.accessToken,
        transport: transport
    )
    try await coordinator.connect()
    try await pumpDirectory(coordinator: coordinator, directoryStore: directoryStore)
    try await coordinator.requestPTT(
        channelID: "site_27175.main",
        idempotencyKey: "ptt-wss-hub-close",
        wireNonce: "nonce_hub_close_597"
    )
    try await pumpUntilPTTSettled(coordinator: coordinator, store: store, wantGranted: true)
  guard case .granted = await store.snapshot.ptt else {
        Issue.record("expected grant before hub-initiated close")
        return
    }
    let affinity = await store.snapshot.sessionAffinityID
    try await transport.send(Data("{not-valid-json".utf8))
    var hubClosed = false
    for _ in 0..<32 {
        do {
            try await coordinator.ingestInbound()
        } catch ArcSignalingTransportError.readerStopped {
            hubClosed = true
            break
        }
    }
    #expect(hubClosed)
    #expect(await store.snapshot.ptt == .idle)
    #expect(await store.snapshot.phase == .disconnected)
    #expect(await store.snapshot.sessionLeaseToken == nil)
    try await coordinator.reconnect(sessionAffinityHint: affinity)
    #expect(await store.snapshot.phase == .active)
    #expect(await store.snapshot.ptt == .idle)
    await coordinator.disconnect()
}

@Test(.timeLimit(.minutes(1)))
func labHubRejectsUpgradeWithoutBearerOnClearLoopback() async throws {
    let harness = try loadRequiredLabHarness()
    let signaling = try #require(URL(string: harness.clearLoopback.signalingURL))
    let config = URLSessionConfiguration.ephemeral
    let session = URLSession(configuration: config)
    defer { session.invalidateAndCancel() }
    let task = session.webSocketTask(with: URLRequest(url: signaling))
    task.resume()
    do {
        _ = try await task.receive()
        Issue.record("expected hub to reject WebSocket upgrade without Bearer")
    } catch {
        #expect(Bool(true))
    }
    task.cancel(with: .goingAway, reason: nil)
    try await Task.sleep(for: .milliseconds(100))
}
}