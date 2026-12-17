# ARC Command lab TestFlight — release checklist (#541)

Copy into a #541 comment or release note when uploading a build. Full context:
[testflight-release-readiness.md](./testflight-release-readiness.md).

**Build metadata**

- [ ] Git SHA: `________________`
- [ ] `MARKETING_VERSION` / `CURRENT_PROJECT_VERSION`: `____` / `____`
- [ ] Bundle ID (matches App Store Connect): `________________`
- [ ] TestFlight build number processed in App Store Connect: `____`

**Gates (all required)**

- [ ] SKU is **mock Hub only** — no production Command Hub URL in this build
- [ ] **No live RF** / GPIO / repeater TX from this app
- [ ] GearBox approved scope for this upload documented on #541
- [ ] No changes under `src/` repeater **core** real-time paths in this release branch

**Signing**

- [ ] `Config/Local.xcconfig` present locally (not committed) with org `DEVELOPMENT_TEAM`
- [ ] `PRODUCT_BUNDLE_IDENTIFIER` is registered App ID (not `com.example.arccommand.lab`)
- [ ] Archive signed with **Distribution** cert; uploaded via Organizer

**Entitlements (verify in signed archive)**

- [ ] Background Modes: **Audio** only if this build explicitly enables receive spike; otherwise **none**
- [ ] **No** Push to Talk entitlement
- [ ] **No** `voip` or `push-to-talk` `UIBackgroundModes` entries

**Privacy**

- [ ] No `NSMicrophoneUsageDescription` unless TX/mic code is in this build
- [ ] App Privacy questionnaire matches mock-only (no collection) or updated for auth if applicable

**Automated smoke (SIMULATED)**

- [ ] `SWIFT_TEST_TIMEOUT=600 ./scripts/ci/run-arc-macos-swift-checks.sh` PASS locally or `arc-macos-swift` PASS on PR

**Manual smoke**

- [ ] B1–B4 simulator LabHost (iPhone + iPad) PASS
- [ ] C1–C4 signed device PASS (or N/A with reason)
- [ ] D1–D10 only if Background Audio capability enabled; else N/A
- [ ] E1–E3 PWA + repeater regression PASS or scheduled with owner

**Deferred (must stay open / N/A)**

- [ ] F1–F5 not claimed PASS without separate approved issues

**Distribution**

- [ ] Internal TestFlight group only (no external beta without privacy review)
- [ ] Release notes mention **LAB · MOCK HUB** and no production RF
- [ ] **Not** submitted for App Store review in this issue