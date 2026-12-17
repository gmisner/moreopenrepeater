import ArcCommandDesignSystem
import Testing

@Test func arcAppearancesIncludeDimTheme() {
    #expect(ArcAppearance.allCases.count == 3)
    #expect(ArcAppearance.allCases.contains(.dim))
}

@Test func pttPhasesCoverGrantDenyOfflineStale() {
    let phases = Set(ArcPTTPhase.allCases)
    #expect(phases.contains(.granted))
    #expect(phases.contains(.denied))
    #expect(phases.contains(.offline))
    #expect(phases.contains(.stale))
}

@Test func radioActivityLabelsAreNonEmpty() {
    for activity in ArcRadioActivity.allCases {
        #expect(!activity.accessibilityLabel.isEmpty)
        #expect(!activity.shortLabel.isEmpty)
    }
}

@Test func touchTargetFloorMatchesMorA11yDoc() {
    #expect(ArcMetrics.minTouchTarget >= 44)
}

@Test func channelFixtureEquality() {
    let a = ArcChannelFixture(id: "a", name: "A", frequencyLabel: "1", activity: .idle)
    let b = ArcChannelFixture(id: "a", name: "A", frequencyLabel: "1", activity: .idle)
    #expect(a == b)
}

// VoiceOver / contrast CI audits: ./scripts/check-arc-a11y.sh and docs/apps/arc-command-a11y-matrix.md.