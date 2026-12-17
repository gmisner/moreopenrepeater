import Foundation
import ArcCommandSDK
import ArcCommandWatchCompanion

public enum WatchHTTPSReadPhase: String, Sendable, Equatable {
    case idle
    case discovering
    case authenticating
    case active
    case revoked
}

public enum WatchHTTPSReadError: Error, Sendable, Equatable {
    case trustTupleMismatch
    case authFailed
    case readFailed
    case credentialsMissing
}

/// Foreground HTTPS read session for phone-independent Watch (no WSS).
public actor WatchHTTPSReadSession {
    public private(set) var phase: WatchHTTPSReadPhase = .idle
    public private(set) var lastSnapshot: ArcWatchSnapshot?
    public private(set) var sessionID: String?
    public let watchInstallID: String

    private let profile: WatchReadNetworkProfile
    private let discoveryClient: WatchHubDiscoveryClient
    private let auth: OIDCAuthClient
    private let http: ArcWatchHTTPTransport
    private let credentials: SessionCredentialVault
    private let pendingAuth: OIDCPendingAuthorizationStore
    private let lifecycle: ProfileSessionLifecycle
    private let now: @Sendable () -> Date

    public init(
        profile: WatchReadNetworkProfile,
        watchInstallID: String,
        http: ArcWatchHTTPTransport,
        auth: OIDCAuthClient? = nil,
        credentials: SessionCredentialVault = SessionCredentialVault(),
        pendingAuth: OIDCPendingAuthorizationStore = OIDCPendingAuthorizationStore(),
        lifecycle: ProfileSessionLifecycle = ProfileSessionLifecycle(),
        now: @escaping @Sendable () -> Date = { Date() }
    ) {
        self.profile = profile
        self.watchInstallID = watchInstallID
        self.http = http
        self.discoveryClient = WatchHubDiscoveryClient(http: http)
        self.auth = auth ?? WatchHTTPSOIDCClient(http: http)
        self.credentials = credentials
        self.pendingAuth = pendingAuth
        self.lifecycle = lifecycle
        self.now = now
    }

    /// Phone credentials must never populate this vault — use a dedicated instance per Watch install.
    public func credentialVaultForTest() -> SessionCredentialVault {
        credentials
    }

    public func connectForegroundRead(authorizationCode: String = "lab-code") async throws {
        phase = .discovering
        let discovery = try await discoveryClient.fetch(hubBaseURL: profile.hubBaseURL)
        guard profile.trustTupleMatches(discovery: discovery, redirectIssuer: profile.oidcIssuer) else {
            phase = .idle
            throw WatchHTTPSReadError.trustTupleMismatch
        }

        phase = .authenticating
        let oidc = profile.watchOIDCConfiguration()
        let challenge = auth.makePKCEChallenge()
        _ = try pendingAuth.begin(profileID: profile.id, challenge: challenge, now: now())
        _ = try await auth.beginAuthorization(config: oidc, challenge: challenge)
        let pending = try pendingAuth.consume(profileID: profile.id)
        let token = try await auth.exchangeCode(
            config: oidc,
            code: authorizationCode,
            verifier: pending.challenge.verifier
        )
        let subject = token.operatorSubject ?? watchInstallID
        credentials.setAccessSession(
            accessToken: token.accessToken,
            expiresIn: token.expiresIn,
            idToken: token.idToken,
            operatorSubject: subject,
            now: now()
        )
        guard credentials.bearerAuthorizationValue(now: now()) != nil else {
            phase = .idle
            throw WatchHTTPSReadError.authFailed
        }

        try await fetchReadSnapshot(discovery: discovery)
        sessionID = "watch-read-\(watchInstallID.prefix(8))"
        phase = .active
    }

    public func refreshReadSnapshot() async throws {
        guard phase == .active else { throw WatchHTTPSReadError.credentialsMissing }
        let discovery = try await discoveryClient.fetch(hubBaseURL: profile.hubBaseURL)
        try await fetchReadSnapshot(discovery: discovery)
    }

    public func logout() async {
        await lifecycle.logout(profileID: profile.id, credentials: credentials, pending: pendingAuth)
        lastSnapshot = nil
        sessionID = nil
        phase = .idle
    }

    private func fetchReadSnapshot(discovery: WatchHubDiscoveryDocument) async throws {
        guard let bearer = credentials.bearerAuthorizationValue(now: now()) else {
            throw WatchHTTPSReadError.credentialsMissing
        }
        let url = discovery.readSnapshotURL(hubBaseURL: profile.hubBaseURL)
        var request = URLRequest(url: url)
        request.httpMethod = "GET"
        request.setValue(bearer, forHTTPHeaderField: "Authorization")
        let response = try await http.data(for: request)
        if response.statusCode == 401 {
            await logout()
            phase = .revoked
            throw WatchHTTPSReadError.readFailed
        }
        guard (200 ..< 300).contains(response.statusCode) else {
            throw WatchHTTPSReadError.readFailed
        }
        let payload = try JSONDecoder().decode(WatchHTTPSReadPayload.self, from: response.body)
        lastSnapshot = payload.asWatchSnapshot(nowPhoneUnavailable: true)
    }
}