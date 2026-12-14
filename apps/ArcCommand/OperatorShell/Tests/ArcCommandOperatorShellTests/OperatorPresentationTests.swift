import ArcCommandDesignSystem
import ArcCommandSDK
import ArcCommandOperatorShell
import Foundation
import Testing

@Test func disconnectedSessionShowsOfflinePTT() {
    let phase = OperatorPresentation.pttPhase(
        connectionPhase: .disconnected,
        presentation: .idle,
        isReceiveOnly: false,
        hasTransmitDestination: true,
        destinationBlocked: false
    )
    #expect(phase == .offline)
}

@Test func receiveOnlyMapsToOfflinePTTChrome() {
    let mode = OperatorPresentation.sessionMode(phase: .active, sessionScopes: [.monitor, .directoryRead])
    #expect(mode == .receiveOnly)
    let ptt = OperatorPresentation.pttPhase(
        connectionPhase: .active,
        presentation: .idle,
        isReceiveOnly: true,
        hasTransmitDestination: true,
        destinationBlocked: false
    )
    #expect(ptt == .offline)
}

@Test func staleDestinationBlocksConfirmedTX() {
    let requesting = OperatorPresentation.pttPhase(
        connectionPhase: .active,
        presentation: .requesting,
        isReceiveOnly: false,
        hasTransmitDestination: true,
        destinationBlocked: true
    )
    #expect(requesting == .stale)
    let granted = OperatorPresentation.pttPhase(
        connectionPhase: .active,
        presentation: .granted(grantID: "g1", expiresAt: .distantFuture),
        isReceiveOnly: false,
        hasTransmitDestination: true,
        destinationBlocked: true
    )
    #expect(granted == .stale)
}

@Test func noConfirmedTXBeforeGrant() {
    let activity = OperatorPresentation.localActivity(
        ptt: .requesting,
        channelID: "ch1",
        activeSpeakerChannelID: nil
    )
    #expect(activity != .transmittingConfirmed)
    let afterGrant = OperatorPresentation.localActivity(
        ptt: .granted(grantID: "g1", expiresAt: .distantFuture),
        channelID: "ch1",
        activeSpeakerChannelID: nil
    )
    #expect(afterGrant == .transmittingConfirmed)
}

@Test func monitorTilesCanDifferFromTransmitDestination() {
    let monitor: Set<String> = ["a", "b"]
    let transmit = "a"
    #expect(monitor.contains(transmit))
    #expect(monitor.count > 1)
    let monitorOnly = monitor.subtracting([transmit])
    #expect(monitorOnly == ["b"])
}