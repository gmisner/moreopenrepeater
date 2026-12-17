# ARC Command Design System (ARC-M05)

SwiftUI tokens and reusable components for **native ARC Command** (ADR 0017). This package is **fixtures and previews only** — no production networking, no PTT to hardware, and no changes to the MOR dashboard PWA (`frontend/`).

Parent: [epic #521](https://github.com/gmisner/moreopenrepeater/issues/521) · Story: [#526](https://github.com/gmisner/moreopenrepeater/issues/526)

## Visual language

Matches #521 concept mockups:

| Role | Use |
| --- | --- |
| Dark slate surfaces | App chrome |
| Cyan | Selection / scan emphasis |
| Green | RX / healthy hub |
| Amber | **Confirmed TX** (only after grant acknowledgment) |
| Gray | Idle / offline chrome |
| Red | Faults / deny |

Status is never color-only: every component pairs color with text and SF Symbol icons. Previews show **CONCEPT · SAMPLE DATA** banners.

## Open in Xcode

1. Install Xcode 16+ with iOS 18 SDK.
2. Open `apps/ArcCommand/DesignSystem/Package.swift` (**File → Open**).
3. Select the `ArcCommandDesignSystem` scheme.
4. Open any file under `Sources/…/Previews/` and use **Canvas** (`⌥⌘↩`) for `#Preview` galleries.

**Deployment target:** iOS 18+ / iPadOS 18+ (per ADR 0017 maintainer decisions).

## Package layout

- `Theme/` — `ArcAppearance` (dark / dim / light) and semantic colors
- `Models/` — fixture enums (`ArcPTTPhase`, `ArcRadioActivity`, …)
- `Components/` — adaptive cards, channel tile, activity timeline, speaker, meters, scan, hub health, PTT
- `Previews/` — component gallery and state matrices

## Accessibility

- Interactive controls target **44pt** minimum height (`ArcMetrics.minTouchTarget`), aligned with `design-system/moreopenrepeater/MASTER.md`.
- Combined accessibility labels on tiles, PTT, and health chips.
- Three themes: dark (default), dim (lower glare), light.

### Manual preview checklist (operators / QA)

- [ ] `PTT states` preview: idle → request → grant → deny → release → offline → stale
- [ ] Granted state shows **amber** TX chrome; idle/request do **not** show confirmed TX
- [ ] RX channel uses **green** label + antenna icon; idle uses gray
- [ ] `CONCEPT · SAMPLE DATA` banner visible on gallery screens
- [ ] VoiceOver reads activity words (not color alone)
- [ ] Light / dim / dark segmented picker updates contrast legibly

## Automated checks

From repo root (requires Swift 6 / Xcode toolchain):

```bash
./scripts/check-arc-design-system.sh
./scripts/check-arc-a11y.sh
```

Or:

```bash
cd apps/ArcCommand/DesignSystem && swift test
```

CI runs the same script on `macos-latest` when this package changes.

## Out of scope (other stories)

- Hub wire protocol and REST/WebSocket APIs ([#523](https://github.com/gmisner/moreopenrepeater/issues/523))
- Production app shell ([#527](https://github.com/gmisner/moreopenrepeater/issues/527) operator package), live auth, or device media
- MOR PWA styling changes

## Radio safety

No RF, GPIO, or core PTT paths are touched. UI simulates grant in previews only.