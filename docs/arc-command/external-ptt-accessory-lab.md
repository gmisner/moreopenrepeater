# External PTT accessory — lab / mock slice

Status: **lab draft** — ARC-M17 ([#538](https://github.com/gmisner/moreopenrepeater/issues/538)),
parent epic [#521](https://github.com/gmisner/moreopenrepeater/issues/521). Depends on PTT arbitration
simulation ([#530](https://github.com/gmisner/moreopenrepeater/issues/530)) and
[ptt-arbitration-contract.md](ptt-arbitration-contract.md).

**GearBox / Architect constraints (this PR):**

- Accessory ingress is **momentary hold intent** into the existing handset `ArcPTTHoldController` /
  `ArcSessionCoordinator` only — no latch, toggle TX, alternate grant path, or `src/core` GPIO.
- Mock Hub + `SimulatedCorePTTArbiter` only in CI; **signed iPhone + real accessory** validation is a
  separate bench track ([#533](https://github.com/gmisner/moreopenrepeater/issues/533)) using supported
  public Apple accessory APIs and a **declared** Hub capability (`accessory.ptt` / lab `accessory.ptt.lab`).
- One fresh press → explicit authorized transmit destination; **debounce** duplicate press edges.
- Release, cancel, link loss, audio route loss, app suspension, profile/session change, and core revoke
  **end local intent** immediately (release/cancel + stop hold-driven renewals).
- Reject stale / queued press while disarmed; **fresh press only after release** following session
  change or revoke; **never** treat audio session activation as a grant.
- **Foreground-first**; background or lock-screen PTT requires supported platform behavior plus physical
  evidence ([#533](https://github.com/gmisner/moreopenrepeater/issues/533) / [#538](https://github.com/gmisner/moreopenrepeater/issues/538)).

## Scope

| In this slice | Not in this slice |
| --- | --- |
| `ArcExternalPTTHoldBridge` + capability policy | Production BLE/HID drivers on signed device |
| `ArcLabExternalPTTAccessory` fake button | Latching or toggle-TX accessories |
| Same Hub → core grant path as touch | Live RF or core/Python changes |

## Capability

`hub.welcome` `capabilities` may include:

| String | Meaning |
| --- | --- |
| `accessory.ptt.lab` | Mock Hub / Swift tests may ingest accessory signals |
| `accessory.ptt` | Production gate (future): Hub + client agree accessory path is enabled |

Parsed by `ArcExternalPTTAccessoryCapabilities.parse`. Press is ignored when absent.

## Accessory signal contract (SDK lab)

| Signal | Behavior |
| --- | --- |
| `pttPressed` | Fresh momentary intent → `fingerDownBegan()` when armed, capable, foreground, idle |
| `pttReleased` | `fingerDownEnded()`; re-arms for next press |
| `accessoryLinkLost` / `audioRouteLost` / `applicationSuspended` | `endLocalIntent` |
| `audioSessionActivated` | **No-op** (not a grant) |

Shell hooks: `notifyProfileOrSessionChanged()`, `notifyTransmitRevoked()`.

## Physical integration candidates (investigation only)

No production API is selected here. Bench uses supported public APIs only; see
[#533](https://github.com/gmisner/moreopenrepeater/issues/533).

| Route | Typical devices | iOS notes |
| --- | --- | --- |
| **Bluetooth LE HID** | Handheld PTT pods | `CoreBluetooth` + HID report map |
| **USB / BT HID** | Foot switches | `GameController` / HID button usages |
| **MFi External Accessory** | Legacy radio bridges | `ExternalAccessory` (declining) |
| **Carrier PushToTalk** | Cellular PTT | Not amateur RF grant substitute |

## Verification matrix

| Check | Simulation | Physical (future) |
| --- | --- | --- |
| Press → grant after `tx.decision` | Swift tests | HID + signed iPhone |
| Duplicate press debounced | Swift tests | Oscilloscope / trace |
| Capability / background reject | Swift tests | Product build |
| Session change / revoke disarm | Swift tests | Disconnect + RF trace |
| Audio activation ≠ grant | Swift test | Session interrupt log |

## Code map

- `ArcExternalPTTAccessoryCapabilities.swift`, `ArcExternalPTTAccessoryPolicy.swift`
- `ArcExternalPTTHoldBridge.swift`, `ArcLabExternalPTTAccessory.swift`
- `ExternalPTTAccessoryTests.swift`

## Rollback

Remove bridge types; touch-only hold unchanged. No Hub wire changes required beyond optional capability string in lab welcome.