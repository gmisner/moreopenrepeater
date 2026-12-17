# ARC Command — Watch mock-grant PTT device runbook (#580)

**Audience:** maintainer / GearBox on a **signed Apple Watch** (watchOS 11+) with optional paired iPhone.
**Scope:** Foreground **mock-grant** hold/renew/release lab using in-process `SimulatedCorePTTArbiter` — **no RF, no GPIO, no production Hub WSS, no Push to Talk entitlement claims.**

| Tag | Meaning |
| --- | --- |
| **SIMULATED** | `./scripts/check-arc-watch.sh` (Swift Testing + in-process arbiter). |
| **PHYSICAL** | Steps below; agent did **not** run these without maintainer on-wrist time. |

## Hard stops (this spike)

- Do **not** key a repeater, assert GPIO, or use live Hub signaling for TX.
- Do **not** relay PTT intent over WatchConnectivity (ADR 0020).
- Do **not** enable `PTChannelManager` or production Push to Talk entitlements for this slice.
- Lab timing stays **1 s TTL** and **250 ms** renewal cadence (`ArcCommandConstants`).

## Prerequisites

- Branch with `apps/ArcCommand/WatchCompanion` Ptt lab types (`ArcWatchMockPTTCoordinator`).
- Xcode 16+; local Watch target linking `ArcCommandWatchCompanion` (+ optional `ArcCommandWatchCompanionWatchUI`).
- Mock Hub / arbiter wired in the Watch lab host — reuse `SimulatedCorePTTArbiter` from `ArcCommandSDK`.

## Lab wiring (foreground)

```swift
import ArcCommandSDK
import ArcCommandWatchCompanion

let arbiter = SimulatedCorePTTArbiter()
let ptt = ArcWatchMockPTTCoordinator(
  arbiter: arbiter,
  configuration: .init(
    channelID: "site_27175.main",
    hubGrantSessionKey: "watch:lab-session"
  )
)

// 250 ms timer while finger is down and phase == .granted:
ptt.pumpRenewals()
```

On operator press / release, call `pressBegan()`, `pressEnded()`, or `pressCancelled()`.

## RF-free validation matrix

| Step | Action | Pass criteria |
| --- | --- | --- |
| 1 | Launch Watch lab build (foreground) | No mic/PT entitlement beyond lab host config |
| 2 | Hold mock PTT | Phase → `granted`; arbiter shows active grant |
| 3 | Hold ≥ 2 s | `pumpRenewals()` at 250 ms; grant survives past 1 s TTL |
| 4 | Wrist-down or app suspend during hold | `simulateWristDownOrSuspend()` or OS suspend; renewals stop; grant cleared; **no** auto-resume |
| 5 | Reconnect lab session identity | `applyHubReconnect(hubGrantSessionKey:)`; prior grant not renewed; fresh press required |
| 6 | iPhone signed in + contention | Shared arbiter: second client gets `tx.busy` while Watch holds grant |
| 7 | WC snapshot publish | Read-only snapshot only; `ArcWatchTransmitRelayPolicy` rejects `tx.*` relay payloads |

## Simulated regression (Mac)

```bash
./scripts/check-arc-watch.sh
```

## Rollback

Remove Ptt sources under `WatchCompanion`, this runbook, and revert README pointers. No core/web impact.

**Related:** [ADR 0020](../adr/0020-arc-command-watch-session-ownership-and-transmit.md), [#580](https://github.com/gmisner/moreopenrepeater/issues/580), companion read-only runbook [apple-watch-companion-device-runbook.md](apple-watch-companion-device-runbook.md).