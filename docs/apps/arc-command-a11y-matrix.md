# ARC Command accessibility verification (#540)

Lab-only checks for **OperatorShell**, **iPad dispatch**, and **DesignSystem** native UI. No live RF, GPIO, or repeater core paths.

Parent: [epic #521](https://github.com/gmisner/moreopenrepeater/issues/521) · Story: [#540](https://github.com/gmisner/moreopenrepeater/issues/540)

## Automated (CI / macOS)

From repo root:

```bash
./scripts/check-arc-a11y.sh
```

Runs Swift Testing audits that:

- Assert VoiceOver copy is **substantive** (not a bare color name; activity labels differ from RX/TX shorthand).
- Verify **text contrast** for `ArcColorPalette` across dark / dim / light meets `design-system/moreopenrepeater/MASTER.md` (4.5:1).
- Enforce **44pt** minimum touch target constant (`ArcMetrics.minTouchTarget`).
- Cover operator / dispatch presentation helpers (speaker reference, topology rows, channel availability).

`arc-macos-swift` CI invokes the same script after package unit tests. This is **simulation on macOS SwiftPM** — not a substitute for Simulator VoiceOver.

The MOR dashboard PWA (`frontend/`) keeps its own a11y floors in `MASTER.md` and `docs/agents/dashboard-ui.md`; this matrix does not change Pi-served PWA behavior.

## Manual device matrix (operators / QA)

| Area | Simulator | Physical device | What to verify |
| --- | --- | --- | --- |
| OperatorShell iPhone | Required | Optional | VoiceOver reads scan, session, channels, PTT phase **in words**; confirmed TX only after grant |
| iPad dispatch | Required | Optional | TX destination panel, grid tiles, topology section; stale/offline badges spoken |
| DesignSystem gallery | Required | — | PTT state matrix, channel tile, health chip; **CONCEPT · SAMPLE DATA** banner |
| Dynamic Type | Required | Optional | Settings → Accessibility → Larger Text; layout does not clip primary controls |
| Reduced motion | Optional | — | Scan / activity animations respect system setting |

### VoiceOver spot checks

1. Operator dashboard: toggle monitor on a channel — label says “Monitoring … double tap to stop”.
2. PTT: idle → request → granted — labels move through design-system phases, not color alone.
3. Active speaker row includes opaque `speaker_ref` plus callsign when present (#527).
4. iPad TX panel: “Transmit destination …” or explicit empty state.

### PTT visibility

- **Idle / requesting** must not present confirmed TX chrome.
- **Granted** shows amber confirmed TX only on the **explicit** transmit destination tile.

## Rollback

Remove `scripts/check-arc-a11y.sh` and drop the line from `scripts/ci/run-arc-macos-swift-checks.sh`; delete `ArcAccessibilityPolicy` and audit tests. No wire-protocol or hub contract changes.