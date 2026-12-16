import Foundation
import Testing
@testable import ArcCommandSDK

@Test @MainActor func measuredVsUnavailableMetrics() {
    let unavailable = ArcMeasuredMilliseconds(unavailable: ())
    #expect(unavailable.availability == .unavailable)
    #expect(unavailable.value == nil)
    #expect(unavailable.roundedMilliseconds == nil)

    let measured = ArcMeasuredMilliseconds(measured: 41.6)
    #expect(measured.availability == .measured)
    #expect(measured.roundedMilliseconds == 42)

    let ratio = ArcMeasuredRatio(measured: 1.2)
    #expect(ratio.value == 1)
}

@Test @MainActor func diagnosticsBufferDropsOldestAndCounts() {
    let collector = ArcDiagnosticsCollector(policy: ArcDiagnosticsPolicy(eventCapacity: 8, rttSampleWindow: 8))
    let base = ArcCommandDates.parse("2026-12-14T20:00:00Z")!
    for index in 0..<10 {
        collector.recordPhase(.discovering, at: base.addingTimeInterval(Double(index)))
    }
    #expect(collector.events.count == 8)
    #expect(collector.droppedByCapacity == 2)
}

@Test @MainActor func diagnosticsRedactionRemovesSecretsAndAudio() {
    let collector = ArcDiagnosticsCollector()
    let instant = ArcCommandDates.parse("2026-12-14T20:00:00Z")!
    collector.ingestMeasuredRoundTrip(milliseconds: 12, at: instant)
    let snapshot = ArcSessionSnapshot(
        phase: .active,
        sessionLeaseToken: "lease_token_abc123def456ghi789",
        selectedHubID: "hub.lab"
    )
    let doc = ArcDiagnosticsExporter.makeDocument(
        collector: collector,
        sessionSnapshot: snapshot,
        sessionBootID: "sessboot0000000000000000000001",
        bearerAuthorization: "Bearer eyJhbGciOiJIUzI1NiJ9.secret",
        now: instant
    )
    #expect(doc.sessionLeaseToken == nil)
    #expect(doc.bearerAuthorization == nil)
    let json = try! ArcDiagnosticsExporter.encodeJSON(doc)
    let text = String(data: json, encoding: .utf8)!
    #expect(!text.localizedCaseInsensitiveContains("lease_token_abc"))
    #expect(!text.localizedCaseInsensitiveContains("bearer eyj"))
    #expect(!text.localizedCaseInsensitiveContains("\"audio\""))
    #expect(text.contains("local_signaling_queue_drop_ratio"))

    #expect(
        ArcDiagnosticsRedaction.scrubSignalingPayloadPreview(
            Data("{\"access_token\":\"secret\"}".utf8)
        ) == "[REDACTED]"
    )
    #expect(
        ArcDiagnosticsRedaction.scrubSignalingPayloadPreview(
            Data("{\"audio\":{\"opus\":\"payload\"}}".utf8)
        ) == nil
    )
}

@Test @MainActor func signalingReceiveDoesNotProduceRTT() {
    let collector = ArcDiagnosticsCollector()
    let instant = ArcCommandDates.parse("2026-12-14T20:00:01Z")!
    collector.recordSignalingReceive(at: instant)
    #expect(collector.snapshot.signalingLatencyMs.availability == .unavailable)
    #expect(collector.snapshot.signalingJitterMs.availability == .unavailable)
}

@Test @MainActor func correlatedPingPongProducesRTT() {
    let collector = ArcDiagnosticsCollector()
    let instant = ArcCommandDates.parse("2026-12-14T20:00:02Z")!
    collector.recordCorrelatedSignalingPing(
        correlationID: "ping-1",
        at: instant,
        monotonic: ArcMonotonicInstant(nanosecondsSinceBoot: 1_000_000_000)
    )
    collector.recordCorrelatedSignalingPong(
        correlationID: "ping-1",
        at: instant.addingTimeInterval(0.01),
        monotonic: ArcMonotonicInstant(nanosecondsSinceBoot: 1_025_000_000)
    )
    #expect(collector.snapshot.signalingLatencyMs.availability == .measured)
    #expect(collector.snapshot.signalingLatencyMs.roundedMilliseconds == 25)
}

@Test @MainActor func unmatchedPongLeavesRTTUnavailable() {
    let collector = ArcDiagnosticsCollector()
    let instant = ArcCommandDates.parse("2026-12-14T20:00:03Z")!
    collector.recordCorrelatedSignalingPong(
        correlationID: "orphan",
        at: instant,
        monotonic: ArcMonotonicInstant(nanosecondsSinceBoot: 2_000_000_000)
    )
    #expect(collector.snapshot.signalingLatencyMs.availability == .unavailable)
}

@Test @MainActor func simulatedReceiveDropsSeparateFromQueueDrops() {
    let collector = ArcDiagnosticsCollector()
    let instant = ArcCommandDates.parse("2026-12-14T20:00:04Z")!
    collector.recordSimulatedSignalingReceiveDrop(at: instant)
    collector.recordSignalingSend(at: instant, dropped: true)
    #expect(collector.snapshot.simulatedSignalingReceiveDrops == 1)
    #expect(collector.snapshot.signalingDropped == 1)
    #expect(collector.snapshot.localSignalingQueueDropRatio.availability == .measured)
}

@Test @MainActor func rtpInboundUnavailableUntilIngest() {
    let collector = ArcDiagnosticsCollector()
    #expect(collector.snapshot.rtpInboundPacketLossRatio.availability == .unavailable)
    #expect(collector.snapshot.rtpInboundJitterMs.availability == .unavailable)
    let instant = ArcCommandDates.parse("2026-12-14T20:00:05Z")!
    collector.ingestRtpInboundMediaDiagnostics(
        packetLossRatio: 0.02,
        jitterMilliseconds: 12,
        sampledAt: instant
    )
    #expect(collector.snapshot.rtpInboundPacketLossRatio.availability == .measured)
    #expect(collector.snapshot.rtpInboundJitterMs.roundedMilliseconds == 12)
}

@Test @MainActor func weakNetworkSimulatorRecordsLossAndLatency() async throws {
    let welcomeData = try loadFixture("arc_command_hub_welcome.json")
    guard case .hubWelcome(let template) = try ArcCommandMessageCodec.parse(data: welcomeData) else {
        Issue.record("fixture")
        return
    }
    let hub = MockArcCommandHub(welcomeTemplate: template)
    let link = hub.link
    let inner = InMemorySignalingTransport(link: link, role: .client)
    let collector = ArcDiagnosticsCollector()
    let instrumented = LabInstrumentedSignalingTransport(
        inner: inner,
        collector: collector,
        simulation: LabInstrumentedSignalingTransport.Simulation(
            oneWayLatencyMs: 2,
            receiveDropProbability: 0,
            sendQueueDrops: 0
        ),
        now: { ArcCommandDates.parse("2026-12-14T20:01:00Z")! },
        rng: { 0.99 }
    )
    let discovery = StaticDiscoveryClient(
        document: HubDiscoveryDocument(
            hubID: template.hubID,
            signalingURL: URL(string: "wss://mock.local/signaling")!,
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
        signaling: instrumented,
        now: { ArcCommandDates.parse("2026-12-14T20:01:00Z")! }
    )
    coordinator.diagnosticsCollector = collector
    let now = ArcCommandDates.parse("2026-12-14T20:01:00Z")!
    async let connectResult: Void = coordinator.connect()
    for _ in 0..<120 {
        _ = try await hub.runOnce(now: now)
        if store.snapshot.sessionLeaseToken != nil { break }
        try await Task.sleep(for: .milliseconds(5))
    }
    try await connectResult
    #expect(collector.snapshot.signalingLatencyMs.availability == .unavailable)
    instrumented.simulation = LabInstrumentedSignalingTransport.Simulation(
        oneWayLatencyMs: 5,
        receiveDropProbability: 0,
        sendQueueDrops: 3
    )
    for _ in 0..<3 {
        try? await instrumented.send(Data([0x01]))
    }
    #expect(collector.snapshot.signalingDropped >= 3)
    #expect(collector.snapshot.localSignalingQueueDropRatio.availability == .measured)
}

@Test @MainActor func reconnectStormUpdatesPresentation() {
    var diagnostics = ArcDiagnosticsSnapshot()
    diagnostics.reconnect = .reconnecting
    let summary = ArcConnectionQualityPresentation.summarize(
        sessionPhase: .active,
        diagnostics: diagnostics,
        now: ArcCommandDates.parse("2026-12-14T20:02:00Z")!
    )
    #expect(summary.statusLabel == "Reconnecting to hub")
    #expect(summary.reconnectLabel.contains("progress"))
}

@Test @MainActor func staleMeasurementsMarkImpaired() {
    var diagnostics = ArcDiagnosticsSnapshot(
        signalingLatencyMs: ArcMeasuredMilliseconds(measured: 50),
        lastSampleAt: ArcCommandDates.parse("2026-12-14T19:58:00Z")!
    )
    let summary = ArcConnectionQualityPresentation.summarize(
        sessionPhase: .active,
        diagnostics: diagnostics,
        now: ArcCommandDates.parse("2026-12-14T20:02:00Z")!,
        staleAfterSeconds: 60
    )
    #expect(summary.statusLabel == "Measurements stale")
    #expect(summary.latencyMs.availability == .measured)
}

private func loadFixture(_ name: String) throws -> Data {
    let url = Bundle.module.url(forResource: name.replacingOccurrences(of: ".json", with: ""), withExtension: "json", subdirectory: "Fixtures")!
    return try Data(contentsOf: url)
}

@Test @MainActor func unansweredPingsAreBounded() {
    let collector = ArcDiagnosticsCollector()
    let now = Date(timeIntervalSince1970: 1_700_000_000)
    for i in 0..<(ArcDiagnosticsCollector.maxPendingCorrelatedPings + 10) {
        collector.recordCorrelatedSignalingPing(
            correlationID: "p\(i)",
            at: now,
            monotonic: ArcMonotonicInstant(nanosecondsSinceBoot: UInt64(i) * 1_000)
        )
    }
    // Oldest ping was evicted: its pong yields no RTT sample.
    collector.recordCorrelatedSignalingPong(
        correlationID: "p0",
        at: now,
        monotonic: ArcMonotonicInstant(nanosecondsSinceBoot: 5_000_000)
    )
    #expect(collector.snapshot.signalingLatencyMs.availability == .unavailable)
    // A recent ping still matches.
    let recent = ArcDiagnosticsCollector.maxPendingCorrelatedPings + 9
    collector.recordCorrelatedSignalingPong(
        correlationID: "p\(recent)",
        at: now,
        monotonic: ArcMonotonicInstant(nanosecondsSinceBoot: UInt64(recent) * 1_000 + 2_000_000)
    )
    #expect(collector.snapshot.signalingLatencyMs.availability == .measured)
}
