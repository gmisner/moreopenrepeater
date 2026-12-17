# ArcCommandWatchCompanion (#539)

Paired **read-only** Apple Watch companion projection for ARC Command lab / mock Hub work.
The iPhone owns the Hub session; this package defines the bounded snapshot, WatchConnectivity
application-context codec, redaction, presentation states, and a mock transport for Swift Testing.

**Out of scope (production):** Live RF, core GPIO, production Hub WSS for TX, microphone/media transport, independent Hub sign-in, or using WatchConnectivity as a TX relay.

**Feasibility lab (#580):** `Ptt/ArcWatchMockPTTCoordinator` exercises hold/renew/release against in-process `SimulatedCorePTTArbiter` (mock grants only). See [apple-watch-ptt-mock-device-runbook.md](../../../docs/arc-command/apple-watch-ptt-mock-device-runbook.md).

## Layout

| Target | Role |
| --- | --- |
| `ArcCommandWatchCompanion` | Snapshot builder, codec, redaction, presentation engine, mock publisher/receiver |
| `ArcCommandWatchCompanionWatchUI` | Minimal read-only SwiftUI glance (watchOS); no PTT |

iPhone lab hosts wire `OperatorWatchLabBridge` in `ArcCommandOperatorShell` to publish snapshots during mock sessions.

## Checks

```bash
./scripts/check-arc-watch.sh
```

Included in `./scripts/ci/run-arc-macos-swift-checks.sh` (macOS unit tests only; no physical Watch required).

## Device validation

See [apple-watch-companion-device-runbook.md](../../../docs/arc-command/apple-watch-companion-device-runbook.md).

## Rollback

Remove `apps/ArcCommand/WatchCompanion/`, `scripts/check-arc-watch.sh`, and the `check-arc-watch.sh` line in `run-arc-macos-swift-checks.sh`. No Hub, core, or PWA impact.