# ARC Command Operator Shell (ARC-M06)

SwiftUI **iPhone operator dashboard** for lab / mock Hub sessions ([#527](https://github.com/gmisner/moreopenrepeater/issues/527)). Parent epic [#521](https://github.com/gmisner/moreopenrepeater/issues/521).

## Scope

- Channel list from `ArcDirectoryStore` with **distinct** monitor taps vs TX destination
- Scan / monitor via shared `ArcMonitorController` (ARC-M11 / #532); scan never retargets TX
- Explicit TX destination banner (never silent retarget)
- Active speaker + receive-oriented status (opaque `speaker_ref` in accessibility copy)
- Scan / volume lab controls, network session chip, activity strip (fixtures)
- PTT via **Mock Hub** grant simulation only; confirmed TX chrome after grant

No live RF, GPIO, core repeater, or MOR PWA changes.

## Open in Xcode

1. Xcode 16+ with iOS 18 SDK.
2. Open `apps/ArcCommand/OperatorShell/Package.swift`.
3. Scheme `ArcCommandOperatorShell` — use **Canvas** on `OperatorDashboardView` previews.

## Tests

```bash
./scripts/check-arc-operator-shell.sh
./scripts/check-arc-a11y.sh
./scripts/check-arc-command-sdk.sh
```

**Simulator vs device:** unit tests run on macOS SwiftPM (no UIKit snapshot runner). VoiceOver and layout validation use Xcode previews on iPhone simulators; device smoke is optional before release.

## Rollback

Remove `apps/ArcCommand/OperatorShell` and unlink from CI; SDK/DesignSystem PTT callback changes are backward compatible.