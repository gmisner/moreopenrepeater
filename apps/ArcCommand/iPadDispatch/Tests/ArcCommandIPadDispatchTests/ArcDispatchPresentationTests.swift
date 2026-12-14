import ArcCommandDesignSystem
import Testing
@testable import ArcCommandIPadDispatch
@testable import ArcCommandSDK

@Test func confirmedTxOnlyOnExplicitDestinationAfterGrant() {
    let pttGranted = ArcPTTPresentationPhase.granted(grantID: "g1", expiresAt: .distantFuture)
    let pttRequest = ArcPTTPresentationPhase.requesting

    #expect(
        ArcDispatchPresentation.showsConfirmedTransmit(
            channelID: "site_27175.main",
            ptt: pttGranted,
            transmitChannelID: "site_27175.main"
        )
    )
    #expect(
        !ArcDispatchPresentation.showsConfirmedTransmit(
            channelID: "site_27175.ip",
            ptt: pttGranted,
            transmitChannelID: "site_27175.main"
        )
    )
    #expect(
        !ArcDispatchPresentation.showsConfirmedTransmit(
            channelID: "site_27175.main",
            ptt: pttRequest,
            transmitChannelID: "site_27175.main"
        )
    )
}

@Test func monitorTileActivityDoesNotFollowTxGrantOnOtherChannel() {
    let activity = ArcDispatchPresentation.tileActivity(
        channelID: "site_27175.ip",
        observedActivity: .receiving,
        ptt: .granted(grantID: "g1", expiresAt: .distantFuture),
        transmitChannelID: "site_27175.main"
    )
    #expect(activity == .receiving)
}

@Test func staleAvailabilityMapsTruthfully() {
    #expect(ArcDispatchPresentation.availability(for: .stale) == .stale)
    #expect(ArcDispatchPresentation.availability(for: .offline) == .offline)
    #expect(ArcDispatchPresentation.availability(for: .unknown) == .unavailable)
}

@Test @MainActor func staleChannelFixtureShowsStaleBadge() async {
    let sessionStore = ArcSessionStateStore(snapshot: ArcSessionSnapshot(phase: .active))
    let directory = ArcDirectoryStore()
    var stale = ipadOnlineChannel(id: "ch.stale", label: "Stale net")
    // applySnapshot re-resolves state from lastSeenAt + freshness policy
    stale.lastSeenAt = ipadDispatchTestNow.addingTimeInterval(
        -(ChannelFreshnessPolicy().staleAfterSeconds + 1)
    )
    directory.applySnapshot(ipadLabSnapshot(channels: [stale]), now: ipadDispatchTestNow)
    let model = ArcDispatchConsoleModel(sessionStore: sessionStore, directoryStore: directory)
    let fixture = model.channelFixtures().first
    #expect(fixture?.availability == .stale)
}

@Test @MainActor func multiChannelFixtureEventsPopulateTimeline() async {
    let sessionStore = ArcSessionStateStore(snapshot: ArcSessionSnapshot(phase: .active))
    let directory = ArcDirectoryStore()
    let model = ArcDispatchConsoleModel(sessionStore: sessionStore, directoryStore: directory)
    let snap = ipadLabSnapshot(channels: [
        ipadOnlineChannel(id: "ch.a", label: "Alpha 146.52"),
        ipadOnlineChannel(id: "ch.b", label: "Bravo 446.0"),
    ])
    directory.applySnapshot(snap, now: ipadDispatchTestNow)
    model.applyLabFixtureEvents([
        ArcDispatchLabActivityEvent(channelID: "ch.a", activity: .receiving),
        ArcDispatchLabActivityEvent(channelID: "ch.b", activity: .receiving),
    ])
    #expect(model.activityTimeline.count == 2)
    #expect(model.channelFixtures().count == 2)
}

@Test @MainActor func explicitTxDestinationIndependentFromMonitor() async {
    let directory = ArcDirectoryStore()
    let snap = ipadLabSnapshot(channels: [
        ipadOnlineChannel(id: "ch.a", label: "Alpha"),
        ipadOnlineChannel(id: "ch.b", label: "Bravo"),
    ])
    directory.applySnapshot(snap, now: ipadDispatchTestNow)
    directory.setMonitorChannelIDs(["ch.b"])
    #expect(directory.setTransmitDestination("ch.a", now: ipadDispatchTestNow) == nil)
    #expect(directory.transmitChannelID == "ch.a")
    #expect(directory.monitorChannelIDs == ["ch.b"])
    let fixtures = ArcDispatchPresentation.channelFixture(
        ref: directory.channels["ch.b"]!,
        frequencyLabel: "TG 2",
        activity: .receiving,
        monitorIDs: directory.monitorChannelIDs,
        transmitChannelID: directory.transmitChannelID,
        selectedChannelID: nil
    )
    #expect(fixtures.isMonitoring)
    #expect(!fixtures.isTransmitDestination)
}