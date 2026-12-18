import Foundation
import Testing
@testable import ArcCommandSDK

@Test @MainActor func accessoryPressReleaseGrantsViaCoreSim() async throws {
    let lab = try await externalPTTConnectedLab()
    let accessory = lab.accessory
    await accessory.simulatePress()
    #expect(lab.store.snapshot.ptt == .requesting)
    try await externalPTTPumpUntilGranted(lab)
    await accessory.simulateRelease()
    try await externalPTTPumpUntilReleased(lab)
    #expect(lab.store.snapshot.ptt == .idle)
}

@Test @MainActor func accessoryReleaseBeforeGrantCancelsRequest() async throws {
    let lab = try await externalPTTConnectedLab()
    let feedback = lab.feedback
    await lab.accessory.simulatePress()
    #expect(lab.store.snapshot.ptt == .requesting)
    await lab.accessory.simulateRelease()
    #expect(lab.store.snapshot.ptt == .idle)
    try await LabSignalingTestPump.step(hub: lab.hub, coordinator: lab.coordinator, now: lab.now())
    #expect(lab.store.snapshot.ptt == .idle)
    #expect(feedback.grantedCount == 0)
}

@Test @MainActor func accessoryDisconnectDuringRequestCancels() async throws {
    let lab = try await externalPTTConnectedLab()
    await lab.accessory.simulatePress()
    #expect(lab.store.snapshot.ptt == .requesting)
    await lab.accessory.simulateDisconnect()
    #expect(lab.store.snapshot.ptt == .idle)
    try await LabSignalingTestPump.step(hub: lab.hub, coordinator: lab.coordinator, now: lab.now())
    #expect(lab.bridge.hold.phase == .idle)
}

@Test @MainActor func accessoryDisconnectDuringGrantReleases() async throws {
    let lab = try await externalPTTConnectedLab()
    await lab.accessory.simulatePress()
    try await externalPTTPumpUntilGranted(lab)
    await lab.accessory.simulateDisconnect()
    try await externalPTTPumpUntilReleased(lab)
    #expect(lab.store.snapshot.ptt == .idle)
    #expect(lab.hub.coreArbiterActiveGrantID(now: lab.now()) == nil)
}

@Test @MainActor func accessorySecondPressAfterBusyDeny() async throws {
    let welcomeData = try externalPTTLoadFixture("arc_command_hub_welcome.json")
    guard case .hubWelcome(let template) = try ArcCommandMessageCodec.parse(data: welcomeData) else { return }
    let sharedArbiter = SimulatedCorePTTArbiter()
    let contractNow = ArcCommandDates.parse("2026-12-14T20:01:00Z")!
    let hubA = MockArcCommandHub(
        welcomeTemplate: template,
        initialChannelStates: ["site_27175.main": .online],
        sessionGrantScopes: [.monitor, .directoryRead, .pttRequest],
        coreArbiter: sharedArbiter
    )
    let hubB = MockArcCommandHub(
        welcomeTemplate: template,
        initialChannelStates: ["site_27175.main": .online],
        sessionGrantScopes: [.monitor, .directoryRead, .pttRequest],
        coreArbiter: sharedArbiter
    )
    let nowFn: @Sendable () -> Date = { contractNow }
    let clientA = externalPTTMakeCoordinator(hub: hubA, template: template, boot: "bootaaaaaaaaaaaaaaaaaaaaaaaaaaa1", now: nowFn)
    let clientB = externalPTTMakeCoordinator(hub: hubB, template: template, boot: "bootbbbbbbbbbbbbbbbbbbbbbbbbbbb2", now: nowFn)
    try await LabSignalingTestPump.connectSession(
        hub: hubA,
        coordinator: clientA.coordinator,
        store: clientA.store,
        directoryStore: clientA.directoryStore,
        now: contractNow
    )
    try await LabSignalingTestPump.connectSession(
        hub: hubB,
        coordinator: clientB.coordinator,
        store: clientB.store,
        directoryStore: clientB.directoryStore,
        now: contractNow
    )
    _ = clientA.directoryStore.setTransmitDestination("site_27175.main", now: contractNow)
    _ = clientB.directoryStore.setTransmitDestination("site_27175.main", now: contractNow)

    let bridgeA = ArcExternalPTTHoldBridge(hold: ArcPTTHoldController(
        coordinator: clientA.coordinator,
        directoryStore: clientA.directoryStore,
        now: nowFn
    ))
    let accessoryB = ArcLabExternalPTTAccessory(bridge: ArcExternalPTTHoldBridge(
        hold: ArcPTTHoldController(
            coordinator: clientB.coordinator,
            directoryStore: clientB.directoryStore,
            now: nowFn
        )
    ))

    await ArcLabExternalPTTAccessory(bridge: bridgeA).simulatePress()
    try await LabSignalingTestPump.pumpUntil(hub: hubA, coordinator: clientA.coordinator, now: contractNow) {
        if case .granted = clientA.store.snapshot.ptt { return true }
        return false
    }

    await accessoryB.simulatePress()
    try await LabSignalingTestPump.pumpUntil(hub: hubB, coordinator: clientB.coordinator, now: contractNow) {
        if case .denied = clientB.store.snapshot.ptt { return true }
        return false
    }
    if case .denied(let code) = clientB.store.snapshot.ptt {
        #expect(code == "tx.busy")
    } else {
        Issue.record("accessory B should see busy deny from shared core arbiter")
    }
}

@Test @MainActor func accessoryDuplicatePressDebounced() async throws {
    let lab = try await externalPTTConnectedLab()
    await lab.accessory.simulatePress()
    #expect(lab.store.snapshot.ptt == .requesting)
    await lab.accessory.simulatePress()
    #expect(lab.bridge.lastPressRejected)
    await lab.accessory.simulateRelease()
    try await externalPTTPumpUntilReleased(lab)
}

@Test @MainActor func accessoryPressRejectedWithoutDeclaredCapability() async throws {
    let lab = try await externalPTTConnectedLab()
    lab.bridge.updatePolicy(ArcExternalPTTAccessoryPolicy(capabilities: ArcExternalPTTAccessoryCapabilities(enabled: false)))
    await lab.accessory.simulatePress()
    #expect(lab.bridge.lastPressRejected)
    #expect(lab.store.snapshot.ptt == .idle)
}

@Test @MainActor func accessoryPressRejectedInBackground() async throws {
    let lab = try await externalPTTConnectedLab()
    lab.bridge.updatePolicy(
        ArcExternalPTTAccessoryPolicy(
            capabilities: .labMockEnabled,
            isApplicationForeground: { false }
        )
    )
    await lab.accessory.simulatePress()
    #expect(lab.bridge.lastPressRejected)
    #expect(lab.store.snapshot.ptt == .idle)
}

@Test @MainActor func accessoryAudioActivationDoesNotRequestGrant() async throws {
    let lab = try await externalPTTConnectedLab()
    await lab.accessory.simulateAudioSessionActivated()
    #expect(lab.store.snapshot.ptt == .idle)
    await lab.accessory.simulatePress()
    #expect(lab.store.snapshot.ptt == .requesting)
}

@Test @MainActor func accessorySessionChangeRequiresReleaseBeforeFreshPress() async throws {
    let lab = try await externalPTTConnectedLab()
    await lab.accessory.simulatePress()
    try await externalPTTPumpUntilGranted(lab)
    await lab.bridge.notifyProfileOrSessionChanged()
    try await externalPTTPumpUntilReleased(lab)
    #expect(lab.bridge.isArmedForFreshPress == false)
    await lab.accessory.simulatePress()
    #expect(lab.bridge.lastPressRejected)
    await lab.accessory.simulateRelease()
    #expect(lab.bridge.isArmedForFreshPress)
    await lab.accessory.simulatePress()
    try await externalPTTPumpUntilGranted(lab)
}

@Test @MainActor func accessoryRevokeEndsIntentUntilRelease() async throws {
    let lab = try await externalPTTConnectedLab()
    await lab.accessory.simulatePress()
    try await externalPTTPumpUntilGranted(lab)
    try await lab.hub.revokeActiveTransmitGrant(now: lab.now())
    try await LabSignalingTestPump.step(hub: lab.hub, coordinator: lab.coordinator, now: lab.now())
    await lab.bridge.notifyTransmitRevoked()
    #expect(lab.bridge.isArmedForFreshPress == false)
    await lab.accessory.simulatePress()
    #expect(lab.bridge.lastPressRejected)
    await lab.accessory.simulateRelease()
    await lab.accessory.simulatePress()
    try await externalPTTPumpUntilGranted(lab)
}

// MARK: - Lab helpers

private struct ExternalPTTLab {
    let hub: MockArcCommandHub
    let coordinator: ArcSessionCoordinator
    let store: ArcSessionStateStore
    let directoryStore: ArcDirectoryStore
    let bridge: ArcExternalPTTHoldBridge
    let accessory: ArcLabExternalPTTAccessory
    let feedback: ExternalPTTTestFeedback
    let now: () -> Date
}

private final class ExternalPTTTestFeedback: ArcPTTPermitFeedback, @unchecked Sendable {
    var grantedCount = 0

    func permitRequesting() async {}
    func permitGranted() async { grantedCount += 1 }
    func permitDenied(code: String) async {}
    func permitBusy() async {}
    func permitReleased() async {}
    func permitLeaseExpired() async {}
}

@MainActor
private func externalPTTConnectedLab() async throws -> ExternalPTTLab {
    let welcomeData = try externalPTTLoadFixture("arc_command_hub_welcome.json")
    guard case .hubWelcome(let template) = try ArcCommandMessageCodec.parse(data: welcomeData) else {
        throw NSError(domain: "ExternalPTT", code: 1)
    }
    let now: @Sendable () -> Date = { ArcCommandDates.parse("2026-12-14T20:01:00Z")! }
    let hub = MockArcCommandHub(
        welcomeTemplate: template,
        initialChannelStates: ["site_27175.main": .online],
        sessionGrantScopes: [.monitor, .directoryRead, .pttRequest]
    )
    let bundle = externalPTTMakeCoordinator(
        hub: hub,
        template: template,
        boot: "bootextptt000000000000000001",
        now: now
    )
    hub.labLeaseRenewalConfirming = bundle.coordinator
    try await LabSignalingTestPump.connectSession(
        hub: hub,
        coordinator: bundle.coordinator,
        store: bundle.store,
        directoryStore: bundle.directoryStore,
        now: now()
    )
    _ = bundle.directoryStore.setTransmitDestination("site_27175.main", now: now())
    let feedback = ExternalPTTTestFeedback()
    let bridge = ArcExternalPTTHoldBridge(
        coordinator: bundle.coordinator,
        directoryStore: bundle.directoryStore,
        feedback: feedback,
        now: now
    )
    bridge.applyHubCapabilities(template.capabilities)
    let accessory = ArcLabExternalPTTAccessory(bridge: bridge)
    return ExternalPTTLab(
        hub: hub,
        coordinator: bundle.coordinator,
        store: bundle.store,
        directoryStore: bundle.directoryStore,
        bridge: bridge,
        accessory: accessory,
        feedback: feedback,
        now: now
    )
}

private struct ExternalPTTCoordBundle {
    let coordinator: ArcSessionCoordinator
    let store: ArcSessionStateStore
    let directoryStore: ArcDirectoryStore
}

@MainActor
private func externalPTTMakeCoordinator(
    hub: MockArcCommandHub,
    template: HubWelcome,
    boot: String,
    now: @escaping @Sendable () -> Date
) -> ExternalPTTCoordBundle {
    let clientTransport = InMemorySignalingTransport(link: hub.link, role: .client)
    let discovery = StaticDiscoveryClient(
        document: HubDiscoveryDocument(
            hubID: template.hubID,
            signalingURL: URL(string: "wss://hub.example-club/signaling")!,
            oidcIssuer: URL(string: "https://auth.example-club/realms/mor")!
        )
    )
    let store = ArcSessionStateStore()
    let directoryStore = ArcDirectoryStore()
    let config = ArcSessionConfiguration(
        hubBaseURL: URL(string: "https://hub.example-club")!,
        selectedHubID: template.hubID,
        clientInstallID: "d4e5f60718293a4b5c6d7e8f901234ab",
        sessionBootID: boot,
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
        signaling: clientTransport,
        now: now,
        scheduleDelay: { _ in },
        automaticTransmitRenewals: false,
        deferTransmitLeaseExpiryToManualEvaluation: true
    )
    hub.labLeaseRenewalConfirming = coordinator
    return ExternalPTTCoordBundle(coordinator: coordinator, store: store, directoryStore: directoryStore)
}

private func externalPTTLoadFixture(_ name: String) throws -> Data {
    let base = name.replacingOccurrences(of: ".json", with: "")
    guard let url = Bundle.module.url(forResource: base, withExtension: "json", subdirectory: "Fixtures") else {
        throw NSError(domain: "ExternalPTTAccessoryTests", code: 1)
    }
    return try Data(contentsOf: url)
}

@MainActor
private func externalPTTPumpUntilGranted(_ lab: ExternalPTTLab) async throws {
    try await LabSignalingTestPump.pumpUntil(hub: lab.hub, coordinator: lab.coordinator, now: lab.now()) {
        if case .granted = lab.store.snapshot.ptt { return true }
        return false
    }
}

@MainActor
private func externalPTTPumpUntilReleased(_ lab: ExternalPTTLab) async throws {
    try await LabSignalingTestPump.pumpUntil(hub: lab.hub, coordinator: lab.coordinator, now: lab.now()) {
        lab.store.snapshot.ptt == .idle
    }
    try await LabSignalingTestPump.pumpUntil(hub: lab.hub, coordinator: lab.coordinator, now: lab.now()) {
        lab.hub.coreArbiterActiveGrantID(now: lab.now()) == nil
    }
}