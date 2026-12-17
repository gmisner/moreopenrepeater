import ArcCommandDesignSystem
import ArcCommandOperatorShell
import Foundation
import Testing
@testable import ArcCommandSDK

@Test func speakerVoiceOverCopyNamesReferenceAndActivity() {
    let identity = SpeakerIdentity(
        speakerRef: "spk_local_1",
        callsign: "W1ABC",
        displayName: "Lab Op",
        sourceSiteID: "site_lab",
        sourceType: .localRF,
        verification: SpeakerVerification(level: .unverified, verifiedAt: nil)
    )
    let label = OperatorPresentation.speakerAccessibilityLabel(identity: identity)
    #expect(ArcAccessibilityPolicy.isVoiceOverLabelSubstantive(label))
    #expect(label.contains("W1ABC"))
    #expect(label.contains("Receiving"))
    #expect(label.contains("spk_local_1"))
}

@Test func operatorPttMappingPreservesSubstantiveVoiceOverLabels() {
    for phase in ArcPTTPhase.allCases {
        #expect(ArcAccessibilityPolicy.isVoiceOverLabelSubstantive(phase.accessibilityLabel))
    }
    #expect(
        OperatorPresentation.pttPhase(
            connectionPhase: .disconnected,
            presentation: .idle,
            isReceiveOnly: false,
            hasTransmitDestination: true,
            destinationBlocked: false
        ).accessibilityLabel == ArcPTTPhase.offline.accessibilityLabel
    )
}

@Test func topologyRowLabelsIncludeKindAndFreshness() {
    let row = ArcTopologyListRow(
        id: "site_1",
        kind: .site,
        title: "Main",
        subtitle: "Site 27175",
        freshness: ArcTopologyFreshnessIndicator(
            state: .online,
            statusLabel: "Fresh",
            systemImageName: "checkmark.circle"
        )
    )
    let label = ArcTopologyPresentation.rowAccessibilityLabel(row)
    #expect(label.contains("Site"))
    #expect(label.contains("Main"))
    #expect(ArcAccessibilityPolicy.isVoiceOverLabelSubstantive(label))
}