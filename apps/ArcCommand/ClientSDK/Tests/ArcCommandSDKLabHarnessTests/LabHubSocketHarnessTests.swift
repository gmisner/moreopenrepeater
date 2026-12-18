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
    for _ in 0..<32 {
        try await coordinator.drainAvailableInbound()
        let ptt = await store.snapshot.ptt
        if case .denied = ptt {
            await coordinator.disconnect()
            return
        }
        if ptt == .idle {
            try await Task.sleep(for: .milliseconds(25))
            continue
        }
    }
    #expect(await store.snapshot.ptt == .idle)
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