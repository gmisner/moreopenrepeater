import ArcCommandSDK
import ArcCommandWatchCompanion
import Foundation
import Testing

private func contractDate(_ raw: String) -> Date {
  ISO8601DateFormatter().date(from: raw)!
}

@Test func snapshotRoundTripThroughApplicationContext() throws {
  let now = contractDate("2026-12-17T20:00:00Z")
  let original = ArcWatchSnapshot(
    snapshotEmittedAt: now,
    profileID: "lab-profile",
    hubID: "hub_lab",
    connectionPhaseSummary: "active",
    iphoneLink: .connected,
    freshnessPolicy: ArcWatchFreshnessPolicyPayload(staleAfterSeconds: 5, offlineAfterSeconds: 15),
    txDestinationChannelID: "site_27175.main",
    txDestinationLabel: "Main",
    monitorTelemetry: ArcWatchMonitorTelemetryPayload(
      modeLabel: "scan",
      focusChannelID: "site_27175.ip",
      admittedMonitorCount: 2
    ),
    channels: [
      ArcWatchChannelRow(channelID: "site_27175.main", label: "Main", state: "online"),
    ],
    pttPhaseLabel: "idle",
    historyTail: [
      ArcWatchHistoryTailRow(
        id: "h1",
        direction: "rx",
        channelID: "site_27175.main",
        channelLabel: "Main",
        startedAt: now.addingTimeInterval(-12)
      ),
    ]
  )

  let context = ArcWatchSnapshotCodec.applicationContext(from: original)
  let decoded = try ArcWatchSnapshotCodec.decode(context)
  #expect(decoded == original)
}

@Test func clearedSnapshotHidesSensitivePresentation() {
  let now = contractDate("2026-12-17T20:00:00Z")
  let cleared = ArcWatchSnapshotBuilder.clearedSnapshot(emittedAt: now)
  let presentation = ArcWatchPresentationEngine.derive(
    snapshot: cleared,
    lastContextReceivedAt: now,
    now: now
  )
  #expect(presentation.hubLink == .cleared)
  #expect(presentation.showsSensitiveFields == false)
  #expect(presentation.snapshot == nil)
}

@Test func iphoneDisconnectedShowsLastContext() {
  let emitted = contractDate("2026-12-17T20:00:00Z")
  let now = emitted.addingTimeInterval(40)
  let snapshot = ArcWatchSnapshot(
    snapshotEmittedAt: emitted,
    connectionPhaseSummary: "failed",
    iphoneLink: .disconnected,
    freshnessPolicy: ArcWatchFreshnessPolicyPayload(staleAfterSeconds: 5, offlineAfterSeconds: 15),
    txDestinationChannelID: "site_27175.main",
    txDestinationLabel: "Main"
  )
  let presentation = ArcWatchPresentationEngine.derive(
    snapshot: snapshot,
    lastContextReceivedAt: emitted,
    now: now
  )
  if case .iphoneDisconnected(let age) = presentation.phoneSync {
    #expect(age >= 39)
  } else {
    Issue.record("expected iphoneDisconnected")
  }
  #expect(presentation.snapshot?.txDestinationLabel == "Main")
}

@Test func staleSyncDistinctFromConfirmedDisconnect() {
  let emitted = contractDate("2026-12-17T20:00:00Z")
  let received = emitted.addingTimeInterval(2)
  let now = received.addingTimeInterval(35)
  let snapshot = ArcWatchSnapshot(
    snapshotEmittedAt: emitted,
    connectionPhaseSummary: "active",
    iphoneLink: .connected,
    freshnessPolicy: ArcWatchFreshnessPolicyPayload(staleAfterSeconds: 5, offlineAfterSeconds: 15)
  )
  var prefs = ArcWatchCompanionPreferences.labDefault
  prefs.staleSyncThresholdSeconds = 30
  let presentation = ArcWatchPresentationEngine.derive(
    snapshot: snapshot,
    lastContextReceivedAt: received,
    now: now,
    preferences: prefs
  )
  if case .staleSync(let since) = presentation.phoneSync {
    #expect(since >= 30)
  } else {
    Issue.record("expected staleSync")
  }
}

@Test func redactionStripsForbiddenKeys() throws {
  var poisoned: [String: Any] = ArcWatchSnapshotCodec.applicationContext(
    from: ArcWatchSnapshot(
      snapshotEmittedAt: Date(),
      connectionPhaseSummary: "active",
      iphoneLink: .connected,
      freshnessPolicy: ArcWatchFreshnessPolicyPayload(staleAfterSeconds: 5, offlineAfterSeconds: 15)
    )
  )
  poisoned["lease_token"] = "secret"
  poisoned["nested"] = ["refresh_token": "abc"]
  let scrubbed = ArcWatchRedaction.scrubApplicationContext(poisoned)
  #expect(scrubbed["lease_token"] == nil)
  let nested = scrubbed["nested"] as? [String: Any]
  #expect(nested?["refresh_token"] == nil)
}

@Test func mockConnectivityPublishReceive() throws {
  let mock = ArcWatchConnectivityMock()
  let receiver = ArcWatchConnectivityReceiver()
  mock.onContextUpdated = { context in
    receiver.applyApplicationContext(context, receivedAt: Date())
  }
  let publisher = ArcWatchSnapshotPublisher(transport: mock)
  let now = contractDate("2026-12-17T20:00:00Z")
  let snap = ArcWatchSnapshot(
    snapshotEmittedAt: now,
    connectionPhaseSummary: "active",
    iphoneLink: .connected,
    freshnessPolicy: ArcWatchFreshnessPolicyPayload(staleAfterSeconds: 5, offlineAfterSeconds: 15),
    txDestinationChannelID: "ch1"
  )
  try publisher.publish(snap)
  #expect(receiver.snapshot?.txDestinationChannelID == "ch1")
}

@Test func phoneProjectionOmitsSessionLeaseToken() throws {
  let welcomeData = try loadFixture("arc_command_hub_welcome.json")
  guard case .hubWelcome(let template) = try ArcCommandMessageCodec.parse(data: welcomeData) else {
    Issue.record("fixture parse failed")
    return
  }
  let now = template.header.emittedAt
  var snapshot = ArcSessionSnapshot(
    phase: .active,
    welcome: template,
    sessionLeaseToken: "must-not-appear-on-watch",
    selectedHubID: template.hubID
  )
  snapshot.channelStates = ["site_27175.main": .online]
  let inputs = ArcWatchSnapshotBuilder.PhoneInputs(
    snapshot: snapshot,
    profileID: "operator-a",
    transmitChannelID: "site_27175.main",
    transmitChannelLabel: "Main",
    channelLabels: ["site_27175.main": "Main"]
  )
  let projected = ArcWatchSnapshotBuilder.build(from: inputs, now: now)
  #expect(!ArcWatchRedaction.snapshotContainsForbiddenMaterial(projected))
  let context = ArcWatchSnapshotCodec.applicationContext(from: projected)
  #expect(context["session_lease_token"] == nil)
  #expect(projected.txDestinationChannelID == "site_27175.main")
}

@Test func complicationPreferenceSwitchesLine() {
  let snapshot = ArcWatchSnapshot(
    snapshotEmittedAt: Date(),
    connectionPhaseSummary: "active",
    iphoneLink: .connected,
    freshnessPolicy: ArcWatchFreshnessPolicyPayload(staleAfterSeconds: 5, offlineAfterSeconds: 15),
    txDestinationChannelID: "tx",
    txDestinationLabel: "TX Label",
    monitorTelemetry: ArcWatchMonitorTelemetryPayload(
      modeLabel: "priority",
      focusChannelID: "focus",
      admittedMonitorCount: 1
    )
  )
  let txPrefs = ArcWatchCompanionPreferences(complicationLine: .txDestination)
  let focusPrefs = ArcWatchCompanionPreferences(complicationLine: .monitorFocus)
  let txView = ArcWatchPresentationEngine.derive(snapshot: snapshot, lastContextReceivedAt: Date(), now: Date(), preferences: txPrefs)
  let focusView = ArcWatchPresentationEngine.derive(snapshot: snapshot, lastContextReceivedAt: Date(), now: Date(), preferences: focusPrefs)
  #expect(txView.complicationPrimaryLabel == "TX Label")
  #expect(focusView.complicationPrimaryLabel == "focus")
}

private func loadFixture(_ name: String) throws -> Data {
  let base = name.replacingOccurrences(of: ".json", with: "")
  guard let url = Bundle.module.url(forResource: base, withExtension: "json", subdirectory: "Fixtures") else {
    throw NSError(domain: "ArcWatchTests", code: 1)
  }
  return try Data(contentsOf: url)
}