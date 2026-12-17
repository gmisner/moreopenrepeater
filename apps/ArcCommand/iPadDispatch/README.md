# ARC Command iPad dispatch dashboard (ARC-M07, #528)

Adaptive **iPad dispatch console** for lab / Mock Hub sessions. Parent epic [#521](https://github.com/gmisner/moreopenrepeater/issues/521).

## Scope

- `NavigationSplitView` sidebar + scrollable **multi-channel tile grid** (concurrent RX fixtures)
- **Fixed TX panel** with explicit destination (never follows monitor/scan alone)
- Monitor taps via `ArcMonitorController` (#532), including visual-only lab mode
- Horizontal **recent activity** timeline (fixture events)
- Hub / site health chips with truthful stale and offline channel badges
- Portrait, landscape, and compact-width layouts via `ArcDispatchLayoutConfiguration`
- PTT via `ArcDispatchPTTInteractor` → `ArcSessionCoordinator` → Mock Hub grant only

Shares **ArcCommandDesignSystem** components and **ArcCommandSDK** directory/session stores. iPhone operator UI ([#527](https://github.com/gmisner/moreopenrepeater/issues/527)) can reuse presentation helpers without sharing this layout shell.

## Checks

```bash
./scripts/check-arc-ipad-dispatch.sh
./scripts/check-arc-a11y.sh
./scripts/check-arc-command-sdk.sh
```

## Radio safety

No RF, GPIO, core PTT, or new wire protocol APIs. Confirmed TX chrome appears only after hub `tx.decision` grant.

## Rollback

Remove `apps/ArcCommand/iPadDispatch/` and revert DesignSystem/SDK touch points; no Pi or PWA deployment impact.