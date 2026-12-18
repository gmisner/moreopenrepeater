import Foundation
import Testing
@testable import ArcCommandSDK

private struct LabHarnessPayload: Decodable {
    let hubBaseURL: String
    let signalingURL: String
    let accessToken: String
    let hubID: String
    let oidcIssuer: String
    let contractNow: String
}

@Test func signalingPolicyRejectsUnoptedClearWebSocket() throws {
    let policy = ArcSignalingConnectionPolicy(
        hubBaseURL: URL(string: "http://127.0.0.1:9281")!,
        allowLoopbackClearWebSocket: false,
        syntheticTestCredentials: true
    )
    let url = URL(string: "ws://127.0.0.1:9281/signaling")!
    #expect(throws: ArcSignalingTransportError.clearWebSocketNotOptIn) {
        try policy.validateSignalingEndpoint(url)
    }
}

@Test func signalingPolicyRejectsRemoteClearWebSocket() throws {
    let policy = ArcSignalingConnectionPolicy(
        hubBaseURL: URL(string: "http://192.168.1.55:9281")!,
        allowLoopbackClearWebSocket: true,
        syntheticTestCredentials: true
    )
    let url = URL(string: "ws://192.168.1.55:9281/signaling")!
    #expect(throws: ArcSignalingTransportError.clearWebSocketNotLoopback) {
        try policy.validateSignalingEndpoint(url)
    }
}

@Test func signalingPolicyRejectsSignalingOriginMismatch() throws {
    let policy = ArcSignalingConnectionPolicy(
        hubBaseURL: URL(string: "https://hub.lab.mor")!,
        pinnedCAData: Data("dummy".utf8),
        allowLoopbackClearWebSocket: true,
        syntheticTestCredentials: true
    )
    let url = URL(string: "wss://evil.example/signaling")!
    #expect(throws: ArcSignalingTransportError.signalingOriginMismatch) {
        try policy.validateSignalingEndpoint(url)
    }
}

private func activeLabHarnessJSON() -> String? {
    guard ProcessInfo.processInfo.environment["MOR_ARC_LAB_HARNESS_ACTIVE"] == "1" else { return nil }
    return ProcessInfo.processInfo.environment["MOR_ARC_LAB_SOCKET_HARNESS"]
}

@Test func rawURLSessionReadsHubWelcomeWhenHarnessPresent() async throws {
    guard let harnessRaw = activeLabHarnessJSON() else { return }
    let harness = try JSONDecoder().decode(LabHarnessPayload.self, from: Data(harnessRaw.utf8))
    let signaling = try #require(URL(string: harness.signalingURL))
    let helloURL = Bundle.module.url(
        forResource: "arc_command_client_hello",
        withExtension: "json",
        subdirectory: "Fixtures"
    )
    let hello = try Data(contentsOf: try #require(helloURL))
    var request = URLRequest(url: signaling)
    request.setValue("Bearer \(harness.accessToken)", forHTTPHeaderField: "Authorization")
    let task = URLSession.shared.webSocketTask(with: request)
    task.resume()
    try await task.send(.string(String(decoding: hello, as: UTF8.self)))
    let message = try await task.receive()
    guard case .string(let text) = message else {
        Issue.record("expected text frame from lab Hub")
        return
    }
    #expect(text.contains("hub.welcome"))
    task.cancel(with: .goingAway, reason: nil)
}

@Test func arcWebSocketTransportReadsHubWelcomeWhenHarnessPresent() async throws {
    guard let harnessRaw = activeLabHarnessJSON() else { return }
    let harness = try JSONDecoder().decode(LabHarnessPayload.self, from: Data(harnessRaw.utf8))
    let hubBase = try #require(URL(string: harness.hubBaseURL))
    let signaling = try #require(URL(string: harness.signalingURL))
    let helloURL = Bundle.module.url(
        forResource: "arc_command_client_hello",
        withExtension: "json",
        subdirectory: "Fixtures"
    )
    let hello = try Data(contentsOf: try #require(helloURL))
    let policy = ArcSignalingConnectionPolicy(
        hubBaseURL: hubBase,
        allowLoopbackClearWebSocket: true,
        syntheticTestCredentials: true
    )
    let transport = ArcWebSocketSignalingTransport(policy: policy)
    try await transport.connect(
        url: signaling,
        options: ArcSignalingConnectOptions(
            bearerAuthorization: "Bearer \(harness.accessToken)",
            profileAuthorized: true
        )
    )
    try await transport.send(hello)
    let reply = try await transport.receive()
    #expect(String(decoding: reply, as: UTF8.self).contains("hub.welcome"))
    await transport.disconnect()
}

@Test func redirectPolicyRejectsUnapprovedURI() {
    let redirect = URL(string: "https://evil.example/oauth/capture")!
    #expect(ArcSignalingConnectionPolicy.redirectURIApproved(redirect) == false)
    #expect(ArcSignalingConnectionPolicy.redirectURIApproved(URL(string: "com.mor.arccommand:/oauth")!) == true)
}

@Test(.timeLimit(.minutes(1)))
func coordinatorConnectsOverLabWebSocketWhenHarnessPresent() async throws {
    guard let harnessRaw = activeLabHarnessJSON() else { return }
    let harness = try JSONDecoder().decode(LabHarnessPayload.self, from: Data(harnessRaw.utf8))
    let hubBase = try #require(URL(string: harness.hubBaseURL))
    let signaling = try #require(URL(string: harness.signalingURL))
    let issuer = try #require(URL(string: harness.oidcIssuer))
    let contractNow = try #require(ArcCommandDates.parse(harness.contractNow))
    let policy = ArcSignalingConnectionPolicy(
        hubBaseURL: hubBase,
        allowLoopbackClearWebSocket: true,
        syntheticTestCredentials: true
    )
    let transport = ArcWebSocketSignalingTransport(policy: policy)
    let store = await MainActor.run { ArcSessionStateStore() }
    let directoryStore = await MainActor.run { ArcDirectoryStore() }
    let coordinator = ArcSessionCoordinator(
        configuration: ArcSessionConfiguration(
            hubBaseURL: hubBase,
            selectedHubID: harness.hubID,
            clientInstallID: "d4e5f60718293a4b5c6d7e8f901234ab",
            sessionBootID: "sessboot00000000000000000000597",
            oidc: OIDCConfiguration(
                issuer: issuer,
                clientID: "arc-command-ios",
                redirectURI: URL(string: "com.mor.arccommand:/oauth")!
            )
        ),
        store: store,
        directoryStore: directoryStore,
        discovery: StaticDiscoveryClient(
            document: HubDiscoveryDocument(hubID: harness.hubID, signalingURL: signaling, oidcIssuer: issuer)
        ),
        signaling: transport,
        auth: LabOIDCAuthClient(accessToken: harness.accessToken, operatorSubject: "operator_gear"),
        now: { contractNow },
        scheduleDelay: { _ in },
        signalingHandshakeTimeoutSeconds: 5
    )
    try await coordinator.connect()
    #expect(await coordinator.labHasCompletedWelcomeHandshake())
    try await coordinator.subscribeDirectory()
    for _ in 0..<12 {
        try await coordinator.drainAvailableInbound()
        if await directoryStore.channels["site_27175.main"] != nil { break }
        try await coordinator.ingestInbound()
    }
    #expect(await directoryStore.channels["site_27175.main"] != nil)
    await coordinator.disconnect()
}

@Test(.timeLimit(.minutes(1)))
func labHubWebSocketTransportHelloLeaseAndTxSmoke() async throws {
    guard let harnessRaw = activeLabHarnessJSON() else { return }
    let harness = try JSONDecoder().decode(LabHarnessPayload.self, from: Data(harnessRaw.utf8))
    let hubBase = try #require(URL(string: harness.hubBaseURL))
    let signaling = try #require(URL(string: harness.signalingURL))
    let issuer = try #require(URL(string: harness.oidcIssuer))
    let contractNow = try #require(ArcCommandDates.parse(harness.contractNow))

    let policy = ArcSignalingConnectionPolicy(
        hubBaseURL: hubBase,
        allowLoopbackClearWebSocket: true,
        syntheticTestCredentials: true
    )
    let transport = ArcWebSocketSignalingTransport(policy: policy)
    let store = await MainActor.run { ArcSessionStateStore() }
    let directoryStore = await MainActor.run { ArcDirectoryStore() }
    let discovery = StaticDiscoveryClient(
        document: HubDiscoveryDocument(hubID: harness.hubID, signalingURL: signaling, oidcIssuer: issuer)
    )
    let coordinator = ArcSessionCoordinator(
        configuration: ArcSessionConfiguration(
            hubBaseURL: hubBase,
            selectedHubID: harness.hubID,
            clientInstallID: "d4e5f60718293a4b5c6d7e8f901234ab",
            sessionBootID: "sessboot00000000000000000000597",
            oidc: OIDCConfiguration(
                issuer: issuer,
                clientID: "arc-command-ios",
                redirectURI: URL(string: "com.mor.arccommand:/oauth")!
            )
        ),
        store: store,
        directoryStore: directoryStore,
        discovery: discovery,
        signaling: transport,
        auth: LabOIDCAuthClient(accessToken: harness.accessToken, operatorSubject: "operator_gear"),
        now: { contractNow },
        scheduleDelay: { _ in },
        signalingHandshakeTimeoutSeconds: 5,
        automaticTransmitRenewals: false,
        deferTransmitLeaseExpiryToManualEvaluation: true
    )

    try await coordinator.connect()
    #expect(await coordinator.labHasCompletedWelcomeHandshake())
    #expect(await store.snapshot.ptt == .idle)

    try await coordinator.subscribeDirectory()
    for _ in 0..<12 {
        try await coordinator.drainAvailableInbound()
        if await directoryStore.channels["site_27175.main"] != nil { break }
        try await coordinator.ingestInbound()
    }
    #expect(await directoryStore.channels["site_27175.main"] != nil)

    try await coordinator.requestPTT(
        channelID: "site_27175.main",
        idempotencyKey: "ptt-hold-sdk-wss-smoke",
        wireNonce: "nonce_sdk_wss_597"
    )
    for _ in 0..<12 {
        try await coordinator.drainAvailableInbound()
        if case .granted = await store.snapshot.ptt { break }
        try await coordinator.ingestInbound()
    }
    guard case .granted(let grantID, _) = await store.snapshot.ptt else {
        Issue.record("expected TX grant from lab Hub over WebSocket")
        return
    }

    try await coordinator.touchUpReleasePTT(grantID: grantID, wireNonce: "nonce_release_sdk_597")
    for _ in 0..<200 {
        try await coordinator.drainAvailableInbound()
        if await store.snapshot.ptt == .idle { break }
        try await Task.sleep(for: .milliseconds(10))
    }
    #expect(await store.snapshot.ptt == .idle)

    let affinity = await store.snapshot.sessionAffinityID
    try await coordinator.reconnect(sessionAffinityHint: affinity)
    #expect(await store.snapshot.ptt == .idle)
    #expect(await coordinator.labHasCompletedWelcomeHandshake())

    await coordinator.disconnect()
}