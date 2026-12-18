import Foundation
import Testing
@testable import ArcCommandSDK

struct LabHarnessClearLoopback: Decodable {
    let hubBaseURL: String
    let signalingURL: String
}

struct LabHarnessVerifiedWss: Decodable {
    let hubBaseURL: String
    let signalingURL: String
    let hubCertificatePem: String
    let wrongHubCertificatePem: String
}

struct LabHarnessVerifiedWssHostnameMismatch: Decodable {
    let hubBaseURL: String
    let signalingURL: String
    let hubCertificatePem: String
}

struct LabHarnessPayload: Decodable {
    let accessToken: String
    let pttDeniedAccessToken: String
    let hubID: String
    let oidcIssuer: String
    let resourceAudience: String
    let contractNow: String
    let clearLoopback: LabHarnessClearLoopback
    let verifiedWss: LabHarnessVerifiedWss
    let verifiedWssHostnameMismatch: LabHarnessVerifiedWssHostnameMismatch
}

enum LabHarnessError: Error, CustomStringConvertible {
    case mustRunViaWssScript
    case harnessNotActive

    var description: String {
        switch self {
        case .mustRunViaWssScript:
            return "ArcCommandSDKLabHarnessTests must run via ./scripts/check-arc-command-sdk-wss.sh (sets MOR_ARC_LAB_HARNESS_REQUIRED)"
        case .harnessNotActive:
            return "lab Hub harness JSON missing; start tests/arc_command_hub/sdk_wss_swift_harness.py via check-arc-command-sdk-wss.sh"
        }
    }
}

func loadRequiredLabHarness() throws -> LabHarnessPayload {
    guard ProcessInfo.processInfo.environment["MOR_ARC_LAB_HARNESS_REQUIRED"] == "1" else {
        throw LabHarnessError.mustRunViaWssScript
    }
    guard ProcessInfo.processInfo.environment["MOR_ARC_LAB_HARNESS_ACTIVE"] == "1",
          let raw = ProcessInfo.processInfo.environment["MOR_ARC_LAB_SOCKET_HARNESS"]
    else {
        throw LabHarnessError.harnessNotActive
    }
    return try JSONDecoder().decode(LabHarnessPayload.self, from: Data(raw.utf8))
}

func loadClientHelloFixture() throws -> Data {
    let helloURL = Bundle.module.url(
        forResource: "arc_command_client_hello",
        withExtension: "json",
        subdirectory: "Fixtures"
    )
    return try Data(contentsOf: try #require(helloURL))
}

func makeLabCoordinator(
    harness: LabHarnessPayload,
    lane: LabHarnessClearLoopback,
    accessToken: String,
    transport: ArcWebSocketSignalingTransport,
    sessionBootID: String = "sessboot00000000000000000000597",
    operatorSubject: String = "operator_gear"
) async -> (
    ArcSessionCoordinator,
    ArcSessionStateStore,
    ArcDirectoryStore
) {
    let hubBase = URL(string: lane.hubBaseURL)!
    let signaling = URL(string: lane.signalingURL)!
    let issuer = URL(string: harness.oidcIssuer)!
    let contractNow = ArcCommandDates.parse(harness.contractNow)!
    let store = await MainActor.run { ArcSessionStateStore() }
    let directoryStore = await MainActor.run { ArcDirectoryStore() }
    let coordinator = ArcSessionCoordinator(
        configuration: ArcSessionConfiguration(
            hubBaseURL: hubBase,
            selectedHubID: harness.hubID,
            clientInstallID: "d4e5f60718293a4b5c6d7e8f901234ab",
            sessionBootID: sessionBootID,
            oidc: OIDCConfiguration(
                issuer: issuer,
                clientID: "arc-command-ios",
                redirectURI: URL(string: "com.mor.arccommand:/oauth")!
            ),
            resourceAudience: harness.resourceAudience
        ),
        store: store,
        directoryStore: directoryStore,
        discovery: StaticDiscoveryClient(
            document: HubDiscoveryDocument(
                hubID: harness.hubID,
                signalingURL: signaling,
                oidcIssuer: issuer,
                resourceAudience: harness.resourceAudience
            )
        ),
        signaling: transport,
        auth: LabOIDCAuthClient(accessToken: accessToken, operatorSubject: operatorSubject),
        now: { contractNow },
        scheduleDelay: { interval in
            try? await Task.sleep(for: .seconds(interval))
        },
        signalingHandshakeTimeoutSeconds: 8,
        automaticTransmitRenewals: false,
        deferTransmitLeaseExpiryToManualEvaluation: true
    )
    return (coordinator, store, directoryStore)
}

func pumpDirectory(coordinator: ArcSessionCoordinator, directoryStore: ArcDirectoryStore) async throws {
    try await coordinator.subscribeDirectory()
    for _ in 0..<32 {
        try await coordinator.drainAvailableInbound()
        if await directoryStore.channels["site_27175.main"] != nil { return }
        try await Task.sleep(for: .milliseconds(25))
    }
    Issue.record("directory snapshot missing site_27175.main")
}

func pumpUntilPTTSettled(
    coordinator: ArcSessionCoordinator,
    store: ArcSessionStateStore,
    wantGranted: Bool
) async throws {
    for _ in 0..<16 {
        try await coordinator.drainAvailableInbound()
        let ptt = await store.snapshot.ptt
        if wantGranted {
            if case .granted = ptt { return }
        } else if ptt == .idle {
            return
        }
        try await coordinator.ingestInbound()
    }
}

/// Waits until Hub returns `tx.decision` denied; fails if granted or still requesting at deadline.
func pumpUntilPTTDenied(
    coordinator: ArcSessionCoordinator,
    store: ArcSessionStateStore,
    maxSteps: Int = 48
) async throws {
    for _ in 0..<maxSteps {
        try await coordinator.drainAvailableInbound()
        switch await store.snapshot.ptt {
        case .denied:
            return
        case .granted:
            Issue.record("expected Hub PTT deny, got grant")
            return
        case .requesting:
            try await coordinator.ingestInbound()
        default:
            try await coordinator.ingestInbound()
        }
    }
    let final = await store.snapshot.ptt
    switch final {
    case .denied:
        return
    case .granted:
        Issue.record("expected Hub PTT deny, got grant")
    case .requesting:
        Issue.record("timed out waiting for Hub PTT deny while still requesting")
    default:
        Issue.record("timed out waiting for Hub PTT deny (ptt=\(final))")
    }
}