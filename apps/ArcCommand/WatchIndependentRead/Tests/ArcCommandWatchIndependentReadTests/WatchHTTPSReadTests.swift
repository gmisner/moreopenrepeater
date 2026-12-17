import Foundation
import Testing
import ArcCommandSDK
import ArcCommandWatchCompanion
@testable import ArcCommandWatchIndependentRead

@Test func watchOIDCAuthorizationURLUsesWatchPublicClient() async throws {
    let http = MockArcWatchHTTPTransport()
    let auth = WatchHTTPSOIDCClient(http: http)
    let profile = labWatchProfile()
    let challenge = auth.makePKCEChallenge()
    let url = try await auth.beginAuthorization(config: profile.watchOIDCConfiguration(), challenge: challenge)
    let query = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems ?? []
  #expect(query.first { $0.name == "client_id" }?.value == "arc-command-watch-read")
  #expect(query.first { $0.name == "code_challenge_method" }?.value == "S256")
  #expect(url.absoluteString.contains("protocol/openid-connect/auth"))
}

@Test func phoneAndWatchCredentialVaultsStayIsolated() async throws {
    let phoneVault = SessionCredentialVault()
    let watchVault = SessionCredentialVault()
    let fixed = Date(timeIntervalSince1970: 1_000_000)
    phoneVault.setAccessSession(accessToken: "phone-token", expiresIn: 300, idToken: nil, operatorSubject: "phone", now: fixed)
    watchVault.setAccessSession(accessToken: "watch-token", expiresIn: 300, idToken: nil, operatorSubject: "watch", now: fixed)
    #expect(phoneVault.accessTokenValue(now: fixed) == "phone-token")
    #expect(watchVault.accessTokenValue(now: fixed) == "watch-token")
    #expect(phoneVault.accessTokenValue(now: fixed) != watchVault.accessTokenValue(now: fixed))
}

@Test func foregroundHTTPSReadSessionFetchesDiscoveryOIDCAndSnapshot() async throws {
    let discoveryData = try loadWatchFixture("arc_watch_hub_discovery.json")
    let snapshotData = try loadWatchFixture("arc_watch_read_snapshot.json")
    let tokenData = try loadWatchFixture("oidc_token_response.json")
    let http = MockArcWatchHTTPTransport()

    await http.register(pathSuffix: "arc-command-hub.json") { _ in
        ArcWatchHTTPResponse(statusCode: 200, body: discoveryData)
    }
    await http.register(pathSuffix: "token") { _ in
        ArcWatchHTTPResponse(statusCode: 200, body: tokenData)
    }
    await http.register(pathSuffix: "read-snapshot") { request in
        let auth = request.value(forHTTPHeaderField: "Authorization") ?? ""
        guard auth == "Bearer watch-lab-access-jwt" else {
            return ArcWatchHTTPResponse(statusCode: 401, body: Data())
        }
        return ArcWatchHTTPResponse(statusCode: 200, body: snapshotData)
    }

    let fixed = Date(timeIntervalSince1970: 1_700_000_000)
    let session = WatchHTTPSReadSession(
        profile: labWatchProfile(),
        watchInstallID: "watch-install-001",
        http: http,
        now: { fixed }
    )
    try await session.connectForegroundRead()

    let phase = await session.phase
    #expect(phase == .active)
    let snapshot = await session.lastSnapshot
    #expect(snapshot?.hubID == "hub_dispatch_1")
    #expect(snapshot?.iphoneLink == .disconnected)
    #expect(snapshot?.channels.first?.channelID == "site_27175.main")

    let presentation = ArcWatchIndependentPresentationEngine.derive(snapshot: snapshot, now: fixed)
    #expect(presentation.hubLink == .hubActive)
    #expect(presentation.phoneUnavailableAssumed)
}

@Test func readSnapshot401RevokesWatchSession() async throws {
    let discoveryData = try loadWatchFixture("arc_watch_hub_discovery.json")
    let snapshotData = try loadWatchFixture("arc_watch_read_snapshot.json")
    let http = MockArcWatchHTTPTransport()
    let readCount = LockedCounter()
    await http.register(pathSuffix: "arc-command-hub.json") { _ in
        ArcWatchHTTPResponse(statusCode: 200, body: discoveryData)
    }
    await http.register(pathSuffix: "token") { _ in
        ArcWatchHTTPResponse(statusCode: 200, body: try loadWatchFixture("oidc_token_response.json"))
    }
    await http.register(pathSuffix: "read-snapshot") { _ in
        let n = readCount.increment()
        if n == 1 {
            return ArcWatchHTTPResponse(statusCode: 200, body: snapshotData)
        }
        return ArcWatchHTTPResponse(statusCode: 401, body: Data("{\"error\":\"revoked\"}".utf8))
    }

    let fixed = Date(timeIntervalSince1970: 1_700_000_000)
    let session = WatchHTTPSReadSession(
        profile: labWatchProfile(),
        watchInstallID: "watch-install-revoke",
        http: http,
        now: { fixed }
    )
    try await session.connectForegroundRead()
    await #expect(throws: WatchHTTPSReadError.readFailed) {
        try await session.refreshReadSnapshot()
    }
    let phase = await session.phase
    #expect(phase == .revoked)
    let vault = await session.credentialVaultForTest()
    #expect(vault.accessTokenValue(now: fixed) == nil)
}

private final class LockedCounter: @unchecked Sendable {
    private let lock = NSLock()
    private var value = 0
    func increment() -> Int {
        lock.lock()
        defer { lock.unlock() }
        value += 1
        return value
    }
}

private func labWatchProfile() -> WatchReadNetworkProfile {
    WatchReadNetworkProfile(
        id: "profile_watch_lab",
        name: "Lab watch read",
        hubBaseURL: URL(string: "https://hub.lab.mor")!,
        expectedHubID: "hub_dispatch_1",
        oidcIssuer: URL(string: "https://auth.lab.mor/realms/arc")!,
        resourceAudience: "hub://hub_dispatch_1",
        watchPublicClientID: "arc-command-watch-read"
    )
}