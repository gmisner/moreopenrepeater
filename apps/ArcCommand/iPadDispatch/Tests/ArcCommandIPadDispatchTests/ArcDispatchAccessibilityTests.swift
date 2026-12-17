import ArcCommandDesignSystem
import Testing
@testable import ArcCommandIPadDispatch
@testable import ArcCommandSDK

@Test func channelAvailabilityVoiceOverLabelsAreSubstantive() {
    let states: [ChannelState] = [.online, .degraded, .stale, .offline, .unknown]
    for state in states {
        let availability = ArcDispatchPresentation.availability(for: state)
        #expect(ArcAccessibilityPolicy.isVoiceOverLabelSubstantive(availability.accessibilityLabel))
        #expect(ArcAccessibilityPolicy.isVoiceOverLabelSubstantive(availability.label))
    }
}

@Test func transmitDestinationFixtureFlagsSurfaceInTileSemantics() {
    let fixture = ArcDispatchPresentation.channelFixture(
        ref: ipadOnlineChannel(id: "ch.tx", label: "Alpha"),
        frequencyLabel: "146.52",
        activity: .idle,
        monitorIDs: [],
        transmitChannelID: "ch.tx",
        selectedChannelID: "ch.tx"
    )
    #expect(fixture.isTransmitDestination)
    #expect(ArcAccessibilityPolicy.isVoiceOverLabelSubstantive(fixture.availability.accessibilityLabel))
    #expect(fixture.activity.accessibilityLabel == "Idle")
}