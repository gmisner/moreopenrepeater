# ARC Command — Apple Watch companion feasibility (#539)

Status: **feasibility + paired read-only lab spike** (2026-12-17). Parent epic
[#521](https://github.com/gmisner/moreopenrepeater/issues/521); modular migration
[#221](https://github.com/gmisner/moreopenrepeater/issues/221). Product ADR
[0017](../adr/0017-arc-command-mobile-clients.md); protocol ADR
[0018](../adr/0018-arc-command-handset-hub-protocol.md); wire contract
[arc-command-client.md](../contracts/arc-command-client.md).

**Dependencies (all merged to `main`):** ARC-M03 Client SDK
[#524](https://github.com/gmisner/moreopenrepeater/issues/524), ARC-M10 channel directory
[#531](https://github.com/gmisner/moreopenrepeater/issues/531), ARC-M14 history
[#535](https://github.com/gmisner/moreopenrepeater/issues/535). This doc also draws on
ARC-M11 monitor/scan [#532](https://github.com/gmisner/moreopenrepeater/issues/532).
Architect ruling (2026-12-17, [#539 comment](https://github.com/gmisner/moreopenrepeater/issues/539#issuecomment-7821282955)):
proceed with a **paired mock-only** companion under `apps/ArcCommand` — projection and
presentation only. Implementation code in this slice is lab/mock; production Watch targets
still need maintainer approval per ADR 0017.

Proposed ADR for Watch session ownership and transmit: [#576](https://github.com/gmisner/moreopenrepeater/issues/576) (draft; not implemented here).
Device runbook: [apple-watch-companion-device-runbook.md](apple-watch-companion-device-runbook.md).
Swift package: [WatchCompanion README](../../apps/ArcCommand/WatchCompanion/README.md).

## Problem statement

Operators want a **glanceable** ARC Command surface on Apple Watch: which channel
is active, whether the Hub link is healthy, who is on the air, and timely alerts—
without opening the iPhone app. This document records what is **technically feasible**
under watchOS constraints, how data should **sync from the iPhone SDK**, and what is
**explicitly out of scope** (including all Watch-side transmit).

## Non-goals (normative)

| Out of scope | Rationale |
| --- | --- |
| **Watch transmit (PTT / TX requests / lease renew)** | ADR 0017/0018 place PTT authority on **core** via Hub session leases on the **handset**. **Watch PTT is a v1 product goal, pending ADR [#576](https://github.com/gmisner/moreopenrepeater/issues/576) and physical validation** — not part of the ARC-M18 read-only spike. |
| Direct handset ↔ **ARC Command Hub** from Watch | watchOS blocks low-level networking outside narrow exceptions (TN3135); see [Connectivity](#connectivity-watch-does-not-own-the-hub-session). |
| Live **Opus / WebRTC** RX on Watch | Media plane is WebRTC DTLS-SRTP Opus on iPhone; continuous decode on Watch is poor fit for battery and background policy. |
| Changes to core, FastAPI, PWA, GPIO, or RF | #221 invariants; MOR PWA [#486](https://github.com/gmisner/moreopenrepeater/issues/486) unchanged. |
| New Hub wire message kinds | Companion consumes **projections** of existing SDK state only. |

## Recommended architecture

```text
  ARC Command Hub  ←—— WSS + WebRTC ——→  iPhone ARC Command app
        ^                                      |
        |                              ArcSessionCoordinator
        |                              ArcDirectoryStore / Monitor / History
        |                                      |
        |                          WatchConnectivity (one-way + queued)
        |                                      v
        |                              watchOS companion (read-only UI)
        +—— no direct Watch session ——X
```

**iPhone is the sole Hub client.** The Watch is a **read-only mirror** of a bounded,
redacted snapshot produced on iPhone from `ArcCommandSDK` types already in lab
([ClientSDK README](../../apps/ArcCommand/ClientSDK/README.md)).

Primary Apple APIs (official documentation):

- [WatchConnectivity](https://developer.apple.com/documentation/watchconnectivity) —
  `WCSession` activation, `updateApplicationContext(_:)` for latest state,
  `transferUserInfo(_:)` for queued events, `transferCurrentComplicationUserInfo(_:)`
  for complication budget ([overview](https://developer.apple.com/documentation/watchconnectivity/wcsession)).
- [TN3135: Low-level networking on watchOS](https://developer.apple.com/documentation/technotes/tn3135-low-level-networking-on-watchos) —
  HTTP/HTTPS via `URLSession` allowed; `URLSessionWebSocketTask`, Network framework
  TCP/UDP, and BSD sockets are **not** available for a normal companion app.
- [Background tasks on watchOS](https://developer.apple.com/documentation/watchkit/using-background-tasks) —
  short, throttled refresh; complication on active face improves scheduling.
- [UserNotifications](https://developer.apple.com/documentation/usernotifications) /
  `WKApplication.registerForRemoteNotifications()` — local and remote alerts on Watch.

## Connectivity: Watch does not own the Hub session

ADR 0018 requires **authenticated WSS** bound to OIDC session, **WebRTC** for media,
session lease heartbeat (**2s**), and active TX lease renew (~**250ms** cadence, **1s**
TTL). Those belong on **iPhone** only.

TN3135 states watchOS allows **high-level** HTTP/HTTPS (`URLSession` and APIs built on it)
for all apps, but **low-level** networking (Network framework, `URLSessionWebSocketTask`,
`URLSessionStreamTask`, Bonjour browsers) is blocked except for narrow cases (active audio
streaming, CallKit VoIP, specific tvOS pairing). A companion that opened its own WSS/WebRTC
to Command Hub would fail or remain `.waiting` on device **even if the Simulator appears to work**.

**Implication:** feasibility for “scoped monitoring” on Watch is **iPhone-mediated**:
monitor/scan audio and Hub signaling stay on the phone; the Watch shows **metadata**
derived from the same freshness and directory logic as OperatorShell.

## Feature feasibility

### Scoped monitoring (metadata)

| iPhone capability (SDK) | Watch-feasible projection |
| --- | --- |
| `ArcMonitorController` modes (`ArcMonitorTypes`) — single, scan, priority, **visualOnly** | **Yes — visualOnly-aligned:** channel labels, scan focus channel ID, `MonitorScanTelemetry.modeLabel`, admitted count, last refusal code. |
| Multi-channel **audio** mix / scan | **No on Watch** — no continuous Opus decode; optional future: iPhone plays audio; Watch shows same activity strip. |
| `presence.sites` / active speaker (`speaker_ref` + display metadata) | **Yes** — show opaque ref or operator-approved display field; follow [redaction.md](../contracts/redaction.md). |
| Hub capability gates (`multi.monitor*`) | Watch inherits **refusal state** from iPhone; does not re-negotiate monitors. |

### Active channel display

Feasible fields (from `ArcSessionSnapshot`, directory, and TX destination policy):

- **TX destination** channel ID + label (explicit banner parity with OperatorShell — never silent retarget).
- **Monitor focus** vs TX destination when scan is active (distinct taps per SDK design).
- **Channel state** per ADR 0018 freshness (`online` / `stale` / `offline` / `degraded` / `unknown`).
- **Connection phase** (`ArcConnectionPhase`) summarized as Hub link chip (active / reconnecting / failed).
- **PTT presentation** (`ArcPTTPresentationPhase`) — **display only** on Watch (e.g. “Granted” / “Requesting”); **no** hold-to-talk control.

### Notifications

| Alert type | Feasible delivery | Notes |
| --- | --- | --- |
| Hub session lost / explicit offline | **Yes** | iPhone detects disconnect → push context + optional `UNNotificationRequest` on both targets via WatchConnectivity-triggered local notification on Watch. |
| Channel became **stale** or **offline** (5s / 15s) | **Yes (debounced)** | Compute on iPhone using same policy as Hub; batch Watch updates to avoid notification storms. |
| Active speaker started on **monitored** channel | **Yes (policy-gated)** | Operator-tunable: notify only for TX destination or scan-priority set. |
| TX grant/deny | **Optional read-only** | Mirror phone state; **must not** invite TX from Watch. |
| Remote APNs from Command Hub | **Defer** | Would require Hub push infrastructure and privacy review; not needed for v1 if iPhone is online. |

Use `transferUserInfo` for **queued** alert payloads when the Watch app was not reachable;
use `updateApplicationContext` for **latest** health summary (overwrites prior).

### Complications and Smart Stack

Feasible with **WidgetKit / watchOS complications** fed from the same snapshot:

- Active channel short label + freshness glyph (online/stale/offline).
- Hub link status (session phase ≠ `active` → warning).

`transferCurrentComplicationUserInfo(_:)` consumes **complication time budget**
([WCSession](https://developer.apple.com/documentation/watchconnectivity/wcsession));
updates should be **low frequency** (e.g. on context change or ≥30s throttle unless speaker activity toggles).

[RelevanceKit `date(_:)`](https://developer.apple.com/documentation/relevancekit/relevantcontext/date(_:))
can suggest Smart Stack relevance at known net times; optional P3.

## Sync model (iPhone → Watch)

### Design principles

1. **Single writer:** only the iPhone ARC Command process updates Hub session state.
2. **Projection, not protocol:** Watch payload is **not** `arc_command_message` JSON; it is a versioned **companion snapshot** derived from SDK stores.
3. **Hub monotonic ages:** freshness on Watch displays **ages computed on iPhone** from the last valid site-session update (or wall-clock fallback documented in SDK), using `ChannelFreshnessPolicy` from `hub.welcome` (defaults **5s stale**, **15s offline** per ADR 0018 / `ArcCommandConstants`).
4. **Explicit disconnect:** when iPhone `ArcConnectionPhase` is `disconnected` or session lease revoked, Watch shows **offline immediately** regardless of age (matches `ArcCommandPolicy.channelStateFromLastSeen(..., disconnected: true)`).
5. **Stale snapshot marker:** include `snapshot_emitted_at` (iPhone clock) and `wc_last_received_at` (Watch clock) so UI can show “data from phone Xm ago” if WatchConnectivity lags.

### Proposed snapshot (draft — not a wire contract)

Property-list–friendly dictionary (WatchConnectivity requirement):

| Key | Type | Source (SDK / UI) |
| --- | --- | --- |
| `schema` | String | `"arc.watch.snapshot"` |
| `version` | Int | `1` |
| `snapshot_emitted_at` | ISO8601 | iPhone |
| `hub_id` | String? | `ArcSessionSnapshot.selectedHubID` (`ArcSessionState.swift`) |
| `connection_phase` | String | `ArcConnectionPhase` raw summary |
| `freshness_policy` | `{stale_after_s, offline_after_s}` | `HubWelcome.freshnessPolicy` |
| `tx_destination_channel_id` | String? | Directory / workspace policy |
| `monitor_telemetry` | Object | `MonitorScanTelemetry` subset |
| `channels` | Array | `{id, label, state, last_seen_age_s}` — **no** credentials |
| `active_speaker` | Object? | `{channel_id, speaker_ref, display_name?}` redacted |
| `ptt_phase` | String | `ArcPTTPresentationPhase` — display only |
| `history_tail` | Array? | Optional bounded RX metadata from History module (#535) |

**Transport mapping**

| Data | API | When |
| --- | --- | --- |
| Full snapshot | `updateApplicationContext` | On meaningful session/directory/monitor change; throttle ~1 Hz unless PTT phase changes |
| Alert events | `transferUserInfo` | Speaker start, offline transition, session failed |
| Complication | `transferCurrentComplicationUserInfo` | Throttled subset (active channel + state) |

Watch app **reads** `receivedApplicationContext` on launch and implements
`session(_:didReceiveApplicationContext:)` ([updateApplicationContext](https://developer.apple.com/documentation/watchconnectivity/wcsession/updateapplicationcontext(_:))).

### Stale / disconnected indicators on Watch

Align UI chips with DesignSystem semantics (`ArcNetworkHealthChip`, channel tiles) already used on iPhone/iPad:

| Condition | Watch presentation |
| --- | --- |
| iPhone Hub session not `active` | **Hub offline** — companion cannot trust channel ages |
| `last_seen_age_s` ≥ `stale_after_s` (5) | **Stale** — channel data unreliable; no TX (N/A on Watch anyway) |
| `last_seen_age_s` ≥ `offline_after_s` (15) or explicit disconnect flag | **Offline** |
| Watch has not received context for > N seconds (recommend N=30 lab, tunable) | **Phone link stale** overlay — distinct from Hub stale |

Computation reuses `ArcCommandPolicy.channelStateFromSiteSessionAge` /
`channelStateFromLastSeen` with policy from welcome — **same thresholds as Hub screening**
(ADR 0018: unknown/stale/offline deny **new TX grants** on phone; Watch only reflects state).

## Privacy

- **No** OIDC tokens, refresh tokens, session lease tokens, or WSS URLs with embedded secrets on Watch payload.
- **No** audio, SDP/ICE, or dashboard tokens (inherits ADR 0018 / 0019).
- `speaker_ref` may appear; callsign/display optional per operator profile and redaction policy.
- Notifications should use generic copy on lock screen if iPhone marks sensitivity (future: `UNNotificationInterruptionLevel`).
- Companion data at rest: rely on system Data Protection; do not write Hub credentials to Watch Keychain.

## Battery and background execution

| Workload | Owner | watchOS expectation |
| --- | --- | --- |
| WSS heartbeat + WebRTC | iPhone | Uses iOS background audio / session rules ([#533](https://github.com/gmisner/moreopenrepeater/issues/533)) |
| Snapshot encode + `updateApplicationContext` | iPhone | Batched; only while ARC Command session active or according to BGAppRefresh policy |
| Watch UI refresh | Watch | Driven by context delivery; app may be suspended between updates |
| Background refresh | Watch | `scheduleBackgroundRefresh` is **discretionary**; requires complication on watch face for reasonable scheduling ([Using background tasks](https://developer.apple.com/documentation/watchkit/using-background-tasks)) |
| Continuous network on Watch | — | **Not planned** |

Expect **minutes-scale** worst-case latency when iPhone is backgrounded and Watch is not foreground; UI must show **staleness of phone sync**, not imply live Hub connectivity on Watch.

## Risks

| Risk | Mitigation |
| --- | --- |
| Simulator allows low-level networking; false confidence in Watch Hub client | Bench only on **physical Watch** for any future spike; default architecture stays iPhone-mediated. |
| WatchConnectivity queue backlog | Prefer `updateApplicationContext` for state; size limits on payload; prune `channels` to monitored/destination set. |
| Notification fatigue during scan | Debounce stale/offline; gate speaker alerts on destination/priority channels. |
| Operator assumes Watch is “live” RF view | Copy and UI label as **indirect** / **via iPhone**; show phone-sync age. |
| TX on Watch requested by users | Product/doc gate: separate maintainer approval + ADR amendment before any PTT UI on Watch ([#538](https://github.com/gmisner/moreopenrepeater/issues/538) accessory path is distinct). |

## GearBox product answers (recorded 2026-12-17)

| # | Question | Answer | ARC-M18 spike |
| --- | --- | --- | --- |
| 1 | Implement companion target in `apps/ArcCommand`? | **Yes** — proceed toward watchOS app + extension (not design-only forever). | SwiftPM `WatchCompanion` + watch UI library; Xcode watch target via runbook. |
| 2 | Notification / haptics policy | **User-configurable** event set (net control vs dispatch). | `ArcWatchCompanionPreferences.enabledHapticEvents` (lab). |
| 3 | History on Watch | **Short tail** of transmission metadata (ARC-M14), not live speaker only. | Bounded `history_tail` in snapshot (default 8 rows). |
| 4 | Complication default line | **User-configurable** — TX destination vs monitor focus. | `ArcWatchCompanionPreferences.complicationLine` (presentation only). |
| 5 | Offline iPhone | Show **last context** with prominent **“iPhone disconnected”** (not blank). | `ArcWatchPhoneSyncPresentation.iphoneDisconnected` + last labels. |

**Watch PTT:** GearBox wants PTT from Watch for v1. Architect: **desired for v1, gated on ADR [#576](https://github.com/gmisner/moreopenrepeater/issues/576)** and fail-safe bench evidence. ARC-M18 delivers **no** PTT UI, mic, or lease relay on Watch.

**Cellular / phone-independent operation:** separate **client profile** from ARC-M18. Phone-independent read is tracked in [#579](https://github.com/gmisner/moreopenrepeater/issues/579) under [ADR 0020](../adr/0020-arc-command-watch-session-ownership-and-transmit.md) with [HTTPS/OIDC spike notes](apple-watch-independent-read-spike.md) and a [signed-device matrix](apple-watch-independent-read-device-matrix.md) (phone unavailable).

## Recommended next steps

1. **Merge ARC-M18** read-only spike; exercise on signed paired iPhone+Watch per [device runbook](apple-watch-companion-device-runbook.md).
2. **Draft ADR [#576](https://github.com/gmisner/moreopenrepeater/issues/576)** — Watch session ownership and transmit (PTChannelManager availability, identity, no grant transfer).
3. **Physical soak:** mock Hub monitor + context latency / battery over 1 hour.
4. **Design system:** watch-sized tokens from `ArcCommandDesignSystem` health/channel chips (read-only).
5. **Separate issue** if Hub-push notifications are required without iPhone relay.

## Test strategy (when implementation is approved)

| Phase | What | Hardware |
| --- | --- | --- |
| Unit | Snapshot builder from fixture `ArcSessionSnapshot` + directory; freshness thresholds 5s/15s | macOS SwiftPM |
| Integration | WatchConnectivity mock session; context apply | Simulator pair |
| Soak | Monitor + notifications throttle | Physical iPhone + Watch |
| Regression | PWA + repeater autonomous with ARC Command **disabled** | Pi + phone |

## Rollback

Documentation-only: delete or revert this file. Future Watch target: remove watch extension from Xcode workspace; no Hub/core/PWA impact.

## References

- [WatchConnectivity — communicating with the counterpart app](https://developer.apple.com/documentation/watchconnectivity/wcsession)
- [TN3135 — Low-level networking on watchOS](https://developer.apple.com/documentation/technotes/tn3135-low-level-networking-on-watchos)
- [Using background tasks (watchOS)](https://developer.apple.com/documentation/watchkit/using-background-tasks)
- `apps/ArcCommand/ClientSDK/Sources/ArcCommandSDK/Policy/ArcCommandPolicy.swift` — freshness helpers
- `apps/ArcCommand/ClientSDK/Sources/ArcCommandSDK/Session/ArcSessionState.swift` — session snapshot shape
- [arc-command-client-spikes.md](../research/arc-command-client-spikes.md) — related Apple background risks