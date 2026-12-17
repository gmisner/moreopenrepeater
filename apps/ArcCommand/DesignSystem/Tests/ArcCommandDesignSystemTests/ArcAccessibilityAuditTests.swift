import ArcCommandDesignSystem
import SwiftUI
import Testing

@Test func presentationLabelsAreSubstantiveForVoiceOver() {
    for activity in ArcRadioActivity.allCases {
        #expect(ArcAccessibilityPolicy.isVoiceOverLabelSubstantive(activity.accessibilityLabel))
    }
    #expect(ArcRadioActivity.receiving.accessibilityLabel != ArcRadioActivity.receiving.shortLabel)
    #expect(ArcRadioActivity.transmittingConfirmed.accessibilityLabel != ArcRadioActivity.transmittingConfirmed.shortLabel)
    for phase in ArcPTTPhase.allCases {
        #expect(ArcAccessibilityPolicy.isVoiceOverLabelSubstantive(phase.accessibilityLabel))
        #expect(ArcAccessibilityPolicy.isVoiceOverLabelSubstantive(phase.operatorLabel))
    }
    for health in ArcNetworkHealth.allCases {
        #expect(ArcAccessibilityPolicy.isVoiceOverLabelSubstantive(health.accessibilityLabel))
        #expect(ArcAccessibilityPolicy.isVoiceOverLabelSubstantive(health.label))
    }
    for availability in ArcChannelAvailability.allCases {
        #expect(ArcAccessibilityPolicy.isVoiceOverLabelSubstantive(availability.accessibilityLabel))
        #expect(ArcAccessibilityPolicy.isVoiceOverLabelSubstantive(availability.label))
    }
    for scan in ArcScanState.allCases {
        #expect(ArcAccessibilityPolicy.isVoiceOverLabelSubstantive(scan.label))
    }
}

@Test func semanticPalettesMeetMorTextContrastFloor() {
    for appearance in ArcAppearance.allCases {
        let palette = ArcColorPalette.palette(for: appearance)
        let pairs: [(Color, Color)] = [
            (palette.textPrimary, palette.background),
            (palette.textPrimary, palette.surface),
            (palette.textSecondary, palette.background),
        ]
        for (foreground, background) in pairs {
            let ratio = ArcAccessibilityPolicy.contrastRatio(foreground: foreground, background: background)
            #expect(ratio != nil)
            if let ratio {
                #expect(
                    ratio >= ArcAccessibilityPolicy.minimumTextContrastRatio,
                    "appearance \(appearance.rawValue) contrast \(ratio) below floor"
                )
            }
        }
    }
}

@Test func touchTargetFloorMatchesAccessibilityPolicy() {
    #expect(ArcMetrics.minTouchTarget >= ArcAccessibilityPolicy.minimumTouchTargetPoints)
    #expect(ArcAccessibilityPolicy.minimumTouchTargetPoints >= 44)
}