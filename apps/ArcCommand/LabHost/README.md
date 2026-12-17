# ARC Command Lab Host (#571)

Universal **iOS / iPadOS lab-only** host app that embeds ArcCommand Swift packages against the in-memory **Mock Hub** (`OperatorLabEnvironment`). Parent epic [#521](https://github.com/gmisner/moreopenrepeater/issues/521); modular migration [#221](https://github.com/gmisner/moreopenrepeater/issues/221).

## What you get

| Idiom | UI |
| --- | --- |
| iPhone | `OperatorDashboardView` via `OperatorLabEnvironment.makeConnectedSession(...)` |
| iPad | `ArcDispatchConsoleView` with mock PTT interactor |

A persistent **LAB · MOCK HUB** banner is always visible. No real Hub, OIDC, WebRTC media, RF, GPIO, microphone usage, or `UIBackgroundModes`.

## Simulator (no signing)

1. Open `apps/ArcCommand/LabHost/ArcCommandLabHost.xcodeproj` in Xcode 16+ (iOS 18 SDK).
2. Select scheme **ArcCommandLabHost** and an iPhone or iPad simulator.
3. Run (⌘R).

CI-style build without signing:

```bash
./scripts/check-arc-lab-host.sh
```

Optional destination override:

```bash
ARC_LAB_HOST_DESTINATION='platform=iOS Simulator,name=iPhone 16' ./scripts/check-arc-lab-host.sh
```

## Signed device install

1. Copy `Config/Local.xcconfig.example` to `Config/Local.xcconfig` (git-ignored).
2. Set `DEVELOPMENT_TEAM` to your Apple Developer team ID and optionally `PRODUCT_BUNDLE_IDENTIFIER`.
3. On the device: enable **Developer Mode** (Settings → Privacy & Security).
4. Trust the developer profile when prompted after first install.
5. Select your physical iPhone or iPad as the run destination and build/run from Xcode.

**Free Apple ID note:** personal team provisioning profiles expire after about seven days; rebuild and reinstall when the app stops launching.

## What is NOT in this app

- No connection to a production ARC Command Hub or MOR site
- No live audio capture/playback, WebRTC, or PTT to hardware
- No background audio or VoIP background modes
- TestFlight packaging is **documented only** in [#541](https://github.com/gmisner/moreopenrepeater/issues/541): [testflight-release-readiness.md](../../../docs/arc-command/testflight-release-readiness.md) and [checklist](../../../docs/arc-command/testflight-release-checklist.md) (maintainer upload; mock Hub SKU)

## Packages

Local SwiftPM dependencies (relative paths in the Xcode project):

- `../ClientSDK` → `ArcCommandSDK`
- `../DesignSystem` → `ArcCommandDesignSystem`
- `../OperatorShell` → `ArcCommandOperatorShell`
- `../iPadDispatch` → `ArcCommandIPadDispatch`

## Rollback

Delete `apps/ArcCommand/LabHost/` and remove `scripts/check-arc-lab-host.sh` plus workflow path entries; no Pi, core, or PWA impact.