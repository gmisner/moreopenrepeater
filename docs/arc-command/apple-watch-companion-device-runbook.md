# ARC Command — Apple Watch companion device runbook (#539)

**Audience:** maintainer / GearBox on a **signed paired iPhone + Apple Watch** (watchOS 11+, iOS 18+).
**Scope:** Read-only mock Hub snapshot sync via WatchConnectivity — **no RF, no production Hub, no Watch TX/PTT.**

| Tag | Meaning |
| --- | --- |
| **SIMULATED** | `./scripts/check-arc-watch.sh` on macOS (Swift Testing + mock `WCSession`). |
| **PHYSICAL** | Steps below; agent did **not** run these. |

## Prerequisites

- Apple Developer account; iOS + watchOS app IDs in the **same** App Group / Watch companion pair.
- Xcode 16+; branch with `apps/ArcCommand/WatchCompanion` and `OperatorWatchLabBridge`.
- Do **not** enable Push to Talk entitlement, microphone usage, or independent Hub OIDC on Watch for this spike.
- TN3135: Watch does not own WSS/WebRTC Hub session in this slice — [feasibility](apple-watch-companion-feasibility.md).

## Xcode workspace (manual)

This spike ships SwiftPM libraries first. For on-wrist validation:

1. Open `apps/ArcCommand/LabHost/ArcCommandLabHost.xcodeproj` (or your OperatorShell host).
2. **File → Add Package Dependencies** → add local package `apps/ArcCommand/WatchCompanion`.
3. Add a **watchOS App** target (or watch extension) that links `ArcCommandWatchCompanion` + `ArcCommandWatchCompanionWatchUI`.
4. Add **WatchConnectivity** capability on **both** iOS host and watch targets.
5. Embed the watch app in the iOS host; use the same team / bundle ID prefix.

## iPhone publisher (lab)

After mock Hub connect:

```swift
import ArcCommandOperatorShell
import ArcCommandWatchCompanion

let mockWC = ArcWatchConnectivityMock() // device: replace with WCSession adapter when wired
let bridge = OperatorWatchLabBridge(transport: mockWC)
try bridge.publish(
    session: labSession,
    monitorController: monitor,
    historyStore: coordinator.historyStore,
    profileID: config.profileID,
    now: Date()
)
```

On logout, profile switch, or session lease expiry:

```swift
try bridge.publishLogoutClear(now: Date())
```

## Watch receiver

On `session(_:didReceiveApplicationContext:)`:

```swift
receiver.applyApplicationContext(context, receivedAt: Date())
let model = ArcWatchCompanionViewModel()
model.preferences = /* lab UserDefaults */
model.apply(context: context, receivedAt: Date())
```

Configure lab preferences:

- `ArcWatchCompanionPreferences.enabledHapticEvents` — net-control vs dispatch subset.
- `ArcWatchCompanionPreferences.complicationLine` — TX destination vs monitor focus (presentation only).

## RF-free validation matrix

| Step | Action | Pass criteria |
| --- | --- | --- |
| 1 | Pair Watch; install debug builds | Watch app launches from iPhone host |
| 2 | Connect mock Hub on iPhone | Watch shows Hub **active**, TX destination label |
| 3 | Toggle monitor scan on iPhone | Watch monitor focus line updates within ~5s |
| 4 | Force-quit iPhone app; wait | Watch shows **iPhone disconnected** with **last** labels visible |
| 5 | Stop publishing without disconnect flag | After ~30s lab threshold, Watch shows **Stale sync** |
| 6 | Sign out on iPhone | Watch clears live indicators + history tail |
| 7 | Reconnect; confirm no PTT UI | No hold-to-talk, mic, or grant buttons on Watch |

## Simulated regression (Mac)

```bash
./scripts/check-arc-watch.sh
./scripts/check-arc-operator-shell.sh
```

## Rollback

Remove Watch targets from Xcode; delete WatchCompanion package and check script per [WatchCompanion README](../../apps/ArcCommand/WatchCompanion/README.md).