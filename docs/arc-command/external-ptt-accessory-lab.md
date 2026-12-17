# External PTT accessory — lab / mock slice

Status: **lab draft** — ARC-M17 ([#538](https://github.com/gmisner/moreopenrepeater/issues/538)),
parent epic [#521](https://github.com/gmisner/moreopenrepeater/issues/521). Depends on PTT arbitration
simulation ([#530](https://github.com/gmisner/moreopenrepeater/issues/530)) and
[ptt-arbitration-contract.md](ptt-arbitration-contract.md).

**GearBox approval:** LAB / MOCK only. No `src/core` GPIO, no live RF, no production BLE/HID drivers
in this slice. Maintainer approval required before physical accessory bench or RF traces.

## Scope

| In this slice | Not in this slice |
| --- | --- |
| `ArcExternalPTTHoldBridge` maps press/release/disconnect to `ArcPTTHoldController` | Pairing UI, device allowlists, firmware-specific parsers |
| `ArcLabExternalPTTAccessory` fake button for Swift tests | App Store entitlements proof ([#533](https://github.com/gmisner/moreopenrepeater/issues/533)) |
| Same Hub → core grant path as touch hold (`tx.request` / `tx.decision` / `tx.release`) | Bypassing `SimulatedCorePTTArbiter` or resume-after-expiry |

Touch and accessory are **parallel ingress paths** into the same hold controller; committed PTT state
remains in `ArcSessionCoordinator` (#530).

## Accessory signal contract (SDK lab)

| Signal | Maps to | Fail-safe intent |
| --- | --- | --- |
| `pttPressed` | `fingerDownBegan()` | Request grant for explicit `transmitChannelID` |
| `pttReleased` | `fingerDownEnded()` | Release active grant or cancel in-flight request |
| `accessoryLinkLost` | unkey while `requesting`/`granted`; cancel otherwise | No stuck TX when link drops mid-hold |

## Physical integration candidates (investigation only)

No API is selected here; spikes [#533](https://github.com/gmisner/moreopenrepeater/issues/533) and
maintainer review gate production choice.

| Route | Typical devices | iOS notes | Risks |
| --- | --- | --- | --- |
| **Bluetooth LE HID** | Handheld PTT pods, some radio remote switches | `CoreBluetooth` + GATT HID report map; background delivery varies by profile | Pairing state, reconnect, ambiguous key repeat |
| **Bluetooth Classic / headset hooks** | Wired-remote style PTT on BT audio gear | Often arrives as AVRCP or vendor GATT; not a single Apple API | Vendor fragmentation; may conflict with RX audio session |
| **USB / Lightning HID** | Desktop PTT foot switches, some wired remotes | `GameController` or lower-level HID usage pages (consumer control / button) | iPad-first; iPhone USB-C adapter class |
| **MFi External Accessory** | Legacy radio Bluetooth bridges | `ExternalAccessory` framework; Apple MFi program | Declining; club-specific hardware |
| **Apple PushToTalk / carrier PTT** | Carrier PTT services | Separate from amateur RF path; entitlement-heavy ([#533](https://github.com/gmisner/moreopenrepeater/issues/533)) | Not a substitute for site grant semantics |

**Recommended spike order:** (1) BLE HID report map on a known-good PTT pod in lab, (2) USB HID foot
switch on iPad, (3) vendor-specific radios only after explicit maintainer scope.

## Verification matrix

| Check | Simulation (this PR) | Physical (future) |
| --- | --- | --- |
| Press → grant after `tx.decision` | `ExternalPTTAccessoryTests` + mock Hub/core | HID trace + RF carrier (bench) |
| Release → `tx.release` | Swift tests | Same |
| Disconnect mid-request / mid-grant → idle | Swift tests | Unplug / power-off accessory |
| Busy deny | Shared arbiter contention tests (#530) | Two operators |
| Lease expiry while pressed | Hold tests + accessory release does not auto re-grant | RF off ≤ contract budget |

## Code map

- `apps/ArcCommand/ClientSDK/Sources/ArcCommandSDK/Ptt/ArcExternalPTTHoldBridge.swift`
- `apps/ArcCommand/ClientSDK/Sources/ArcCommandSDK/Ptt/ArcLabExternalPTTAccessory.swift`
- `apps/ArcCommand/ClientSDK/Tests/ArcCommandSDKTests/ExternalPTTAccessoryTests.swift`

## Rollback

Remove bridge types and doc; Operator/iPad shells continue using touch-only `ArcPTTHoldController`.
No Hub or core changes in this slice.