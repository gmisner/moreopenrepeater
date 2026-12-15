import ArcCommandSDK
import ArcCommandOperatorShell
import Foundation
import Testing

@Test @MainActor func labSessionGrantAndReleasePTT() async throws {
    let welcomeData = try loadFixture("arc_command_hub_welcome.json")
    guard case .hubWelcome(let template) = try ArcCommandMessageCodec.parse(data: welcomeData) else {
        Issue.record("fixture parse failed")
        return
    }

    let contractNow = template.header.emittedAt
    let lab = OperatorLabEnvironment.makeConnectedSession(
        welcomeTemplate: template,
        now: { contractNow }
    )
    let model = OperatorDashboardViewModel(
        sessionStore: lab.sessionStore,
        directoryStore: lab.directoryStore,
        now: { contractNow }
    )
    model.attachLabSession(lab)
    await model.connectLab()

    #expect(lab.sessionStore.snapshot.phase == ArcConnectionPhase.active)
    _ = await lab.coordinator.setTransmitDestination("site_27175.main")

    await model.pttPressBegan()
    try await OperatorLabEnvironment.pumpHub(
        lab.hub,
        coordinator: lab.coordinator,
        until: {
            if case .granted = lab.sessionStore.snapshot.ptt { return true }
            return false
        },
        now: contractNow
    )

    if case .granted(let grantID, _) = lab.sessionStore.snapshot.ptt {
        await model.pttPressEnded()
        try await OperatorLabEnvironment.pumpHub(
            lab.hub,
            coordinator: lab.coordinator,
            until: { lab.sessionStore.snapshot.ptt == ArcPTTPresentationPhase.idle },
            now: contractNow.addingTimeInterval(1)
        )
        #expect(lab.sessionStore.snapshot.ptt == ArcPTTPresentationPhase.idle)
        #expect(!grantID.isEmpty)
    } else {
        Issue.record("expected grant before release")
    }
}

private func loadFixture(_ name: String) throws -> Data {
    let base = name.replacingOccurrences(of: ".json", with: "")
    guard let url = Bundle.module.url(forResource: base, withExtension: "json", subdirectory: "Fixtures") else {
        throw NSError(domain: "OperatorShellTests", code: 1)
    }
    return try Data(contentsOf: url)
}