# ADR 0017: ARC Command — iPhone and iPad operator clients

Status: **accepted** (2026-12-14, issue [#522](https://github.com/gmisner/moreopenrepeater/issues/522),
parent epic [#521](https://github.com/gmisner/moreopenrepeater/issues/521),
PR [#542](https://github.com/gmisner/moreopenrepeater/pull/542)).
Maintainer approval recorded on [#522](https://github.com/gmisner/moreopenrepeater/issues/522)
(ARC-M01 thread, December 2026). **Product architecture is locked;** wire
contracts land in [#523](https://github.com/gmisner/moreopenrepeater/issues/523).
**No live RF or production TX/media** until implementation spikes below pass
and separate implementation PRs clear radio-safety gates (#221 / AGENTS.md).

Relates to [#393](https://github.com/gmisner/moreopenrepeater/issues/393),
[#486](https://github.com/gmisner/moreopenrepeater/issues/486),
[#221](https://github.com/gmisner/moreopenrepeater/issues/221).

Inventory: [arc-command-mobile-inventory.md](../research/arc-command-mobile-inventory.md).
Prior phone work: [mobile-operator-client.md](../research/mobile-operator-client.md).

## Context

**ARC Command** (working name, epic #521) is a first-party **iPhone and iPad**
operator experience: authorized channel/talkgroup directory, multi-channel
monitor/scan, explicit TX destination, hold-to-talk with **grant/deny/release**
from the site, topology and health, and dispatch-oriented layouts on iPad.
It targets net controllers and dispatchers away from the physical console.

Separately, [#486](https://github.com/gmisner/moreopenrepeater/issues/486)
already shipped an **installable PWA** over the Mantine dashboard (login,
status, **Listen live** receive-only, Arc read-only status, dashboard Sites hub).
That path remains the **lightweight operator client**; ARC Command does **not**
replace or regress it.

**Arc** (ADRs [0010](0010-arc-inter-repeater-protocol.md)–[0016](0016-openarc-oem-kit-legal.md))
is the **site-to-site** interconnect between repeaters: Noise XX site identity,
`ARC1` media, CBOR control, optional `ARCR` relay. Contracts live in
[arc.md](../contracts/arc.md). The Arc module remains **optional and
disabled by default**; local repeating, ID, TOT, and PTT authority stay in the
**RepeaterController** / core (#221 invariants).

Normative **client** session shape (versioned protocol to **ARC Command Hub**)
is defined in ADR [0018](0018-arc-command-handset-hub-protocol.md) and
[arc-command-client.md](../contracts/arc-command-client.md) ([#523](https://github.com/gmisner/moreopenrepeater/issues/523)).

## Decision record (maintainer, 2026-12-14)

| # | Topic | Decision |
| --- | --- | --- |
| 1 | **Client shell** | **Native SwiftUI** on iPhone and iPad with shared client SDK ([#524](https://github.com/gmisner/moreopenrepeater/issues/524)). Preserve existing **MOR PWA** ([#486](https://github.com/gmisner/moreopenrepeater/issues/486)) as a separate lightweight client — not replaced. |
| 2 | **Multi-site** | **Hub-based.** Self-hostable **ARC Command Hub** aggregating multiple MOR sites; **no mandatory centralized cloud**; design for **future multi-hub** federation. |
| 3 | **Media (handset wire)** | **Opus primary** on the client protocol; **PCM** for internal processing, diagnostics, and optional compatibility. **Latency / quality / Pi resource benchmarks** required before normative media profile freeze (#523 / #529). |
| 4 | **Command adapter** | **Independent modular sidecar** ([#221](https://github.com/gmisner/moreopenrepeater/issues/221)). **FastAPI** remains management/config/status only — **must not own real-time media.** Core retains RF/PTT/TOT/ID. |
| 5 | **Distribution** | **iOS / iPadOS 18+** initially; **TestFlight** for early access; **LAN and private VPN** without required cloud. |
| 6 | **Recording / transcription** | **Disabled and out of MVP**; transmission **metadata only**, with configurable retention and permissions. |
| 7 | **Direct Arc from handset** | **No** handset `ARC1` peer participation in v1. Clients speak to **ARC Command Hub** via documented versioned **client protocol** ([#523](https://github.com/gmisner/moreopenrepeater/issues/523)). |

## Inventory (as of this ADR)

### #393 / Arc inter-repeater

| Area | Record |
| --- | --- |
| Accepted protocol | ADR 0010 (planes, Opus NB, Noise XX, outbound NAT, GMRS voice refuse) |
| Operations | ADR 0011 (API-side link module, core TX arbitration, versioning, deny-list) |
| Gateways | ADR 0012–0013 (legacy profiles, lab auto-bind); research under `docs/research/arc-*-gateway.md` |
| CA / revoke / TG / OEM | ADR 0014–0016 |
| Draft contracts + spikes | [arc.md](../contracts/arc.md), `contracts.arc`, LAN/Noise/relay spikes, conformance v0/v1 research |
| Threat model | [arc-threat-model.md](../research/arc-threat-model.md) — Arc encrypts **IP backhaul**, not OTA RF |

### #486 / mobile operator (shipped)

| Area | Record |
| --- | --- |
| Delivery | **PWA** (Safari Add to Home Screen → standalone) |
| UI | Mobile tab bar, touch layouts in `frontend/`; full config still on desktop patterns |
| Listen | Receive-only WebSocket PCM stream; documented limits (`MAX_AUDIO_STREAMS`) |
| TX from phone | **Not** a #486 goal; no GPIO/PTT ownership |
| Docs | [mobile-operator-client.md](../research/mobile-operator-client.md), [dashboard-ui.md](../agents/dashboard-ui.md) |

### #221 / modular safety (applies to any mobile TX)

- Core continues repeating with API/dashboard down.
- **ARC Command Hub** sidecar must not block real-time audio/PTT in the core.
- Stale or replayed remote TX commands must fail closed; crash or disconnect
  must **unkey** (epic #521 acceptance).

## Product scope (#521) vs preservation (#486)

| Must preserve (non-negotiable) | ARC Command adds (per decisions above + #523) |
| --- | --- |
| PWA install path and dashboard Listen | **SwiftUI** dispatch app + shared SDK (#524) |
| Autonomous local repeater behavior | Authorized **remote** PTT **requests** mediated by core |
| Existing API auth and roles (PWA) | Hub **leases** / grants with expiry ([#525](https://github.com/gmisner/moreopenrepeater/issues/525), #523) |
| Arc as optional site-to-site module | Topology/state via **Command Hub**, not handset Arc wire |

## Radio safety and RF policy (normative)

These inherit ADR 0010/0011 and #221; they constrain implementation:

1. **PTT authority** remains the **core** only. Handsets send **requests** to
   Command Hub; hub and core grant, deny, arbitrate, and apply TOT/ID/GMRS policy.
2. **No direct GPIO / CM108 / serial PTT** from iOS clients.
3. **No confirmed TX UI** until **authoritative grant** (epic #521); GPIO write
   is never proof of RF (#221 observability rule).
4. **No live RF validation** until documented bench tests (weak network + crash
   paths) on approved implementation PRs.
5. **Handsets are not Arc `site_id` peers** in v1. Operator identity uses the
   **client protocol** to Command Hub; repeater **Arc site keys** stay on sites.
6. **Bridge / Part 97–95 policy** unchanged: clients do not bypass GMRS refuse,
   `arc_accept_dtmf_from_link` defaults, or gateway boundaries
   ([arc-threat-model.md](../research/arc-threat-model.md)).

Pattern reference (not built): core-mediated **leases** in
[ADR 0007](0007-shared-radio-lease.md) — heartbeat, expiry, revoke-on-voice-priority.

## Architecture (decided shape)

### A. Client shell

| Option | Role after this ADR |
| --- | --- |
| **PWA (#486)** | **Retained** — lightweight status, Listen, config via dashboard |
| **Capacitor / hybrid** | **Not chosen** for ARC Command |
| **Native SwiftUI + SDK #524** | **Chosen** — background RX, PTT UX, iPad dispatch layouts |

### B. Connectivity

```text
  iPhone/iPad (SwiftUI) --TLS/client protocol--> ARC Command Hub (sidecar)
                                                          |
                    per-site TLS / existing hub patterns  v
                                              MOR site API (mgmt/config)
                                                          |
                                              core (PTT/TOT/ID authority)
```

- **No** direct UDP `ARC1` on the handset in v1.
- **Command Hub** is self-hostable, aggregates **multiple sites**, and may
  evolve to **multi-hub** without a mandatory public cloud.
- Dashboard **Sites** hub polling remains the PWA model; ARC Command Hub is
  the **dispatch real-time** plane (media/control contracts in #523).

### C. Media and control planes

| Plane | PWA today | ARC Command (via Hub + #523) |
| --- | --- | --- |
| **RX audio** | Listen WebSocket PCM (~100 ms) | Multi-stream; **Opus** on handset wire |
| **Status / activity** | Dashboard WS / polling | Directory, speaker identity, stale states |
| **TX control** | No phone TX owner | `request` / `grant` / `deny` / `release` |
| **Arc topology** | `GET /api/arc` | Hub-aggregated view (#536) |

**Opus** is primary on the handset link; **PCM** stays for internal paths and
diagnostics. Normative codec profile freezes only after **benchmarks** (latency,
quality, Pi CPU/RAM under multi-listener load).

### D. Apple platform

SwiftUI enables background audio, Bluetooth, haptics, and accessory PTT (#538).
**Entitlements and on-device behavior** must be validated in spikes ([#533](https://github.com/gmisner/moreopenrepeater/issues/533),
[#530](https://github.com/gmisner/moreopenrepeater/issues/530)) before production TX.

### E. Identity and security

| Layer | PWA today | ARC Command target |
| --- | --- | --- |
| Operator login | Dashboard session / API tokens | Network profiles + Hub auth ([#525](https://github.com/gmisner/moreopenrepeater/issues/525)) |
| Site trust | Per-site TLS; dashboard hub tokens | Hub-to-site trust; **no site private keys on phone** |
| TX authorization | Role gates on API | **Short-lived leases**, heartbeat, revoke on disconnect |
| Arc site trust | On repeater / Arc module | **Not exposed** as handset Arc keys |

## Implementation spikes required (before production TX / media freeze)

These validations **precede** normative client media profiles and live RF:

| Spike | Issues | Validates |
| --- | --- | --- |
| Apple background audio + PTT entitlements | #533, #530 | iOS 18+ sessions, suspend/crash fail-safe, grant UX |
| Multi-channel monitoring feasibility | #532 | CPU/battery, mix/scan limits on phone + Hub |
| Auth, leases, network profiles | #525, #523 | Scoped expiry, replay rejection, Hub multi-site |
| RF policy + fail-safe containment | #530 | Disconnect/unkey, no TX resume, core autonomy |
| Opus on Pi / site resources | #523, #529 | Latency, glitch rate, RAM/CPU vs multi-stream |

## Migration and coexistence

1. **Keep** PWA builds and [mobile-operator-client.md](../research/mobile-operator-client.md)
   install docs current.
2. **Ship** ARC Command as **TestFlight / App Store** (or enterprise) against
   operator-run **Command Hub** — PWA remains optional on the same devices.
3. **Avoid** duplicating config authority on the phone; full `RepeaterConfig`
   editing stays on dashboard/desktop unless a later issue scopes it.
4. Rollback: stop Hub sidecar / remove app; core and PWA unaffected.

## Test strategy

| Phase | What | Hardware |
| --- | --- | --- |
| Contract tests | Grant/deny, stale token, replay (#523) | Simulated |
| Client UX | Directory, scan, TX state machine — **no RF** | Simulator + device |
| Audio | Background, Bluetooth, multi-stream | Physical iPhone/iPad |
| RF / PTT end-to-end | After spikes + bench plan | **Bench** with maintainer sign-off |
| Regression | PWA login, Listen, repeater soak with API restart | Pi + phone |

## Costs and staffing (order-of-magnitude)

| Item | Notes |
| --- | --- |
| PWA maintenance | Dashboard CI (`npm run build` → `web/dist`) |
| Apple Developer + TestFlight | Required for ARC Command |
| Swift SDK + UI (#524–#528, #526) | Epic #523–#541; Watch/accessory (#538–#539) P2 |
| Command Hub sidecar | Supervision, isolation per #221 |
| Security review | Leases + token storage; [arc-threat-model.md](../research/arc-threat-model.md) |

## Approval gate (satisfied) and next work

This ADR is **accepted**. Unblocked:

- [#523](https://github.com/gmisner/moreopenrepeater/issues/523) — client protocol and capability contracts
- [#526](https://github.com/gmisner/moreopenrepeater/issues/526) — UI design system (may proceed in parallel per epic #521)

Implementation PRs that touch TX, audio routing, Hub media, or Arc enablement
remain separate and require the radio-safety checklist per AGENTS.md / #221.

## Considered options (summary)

- **Replace PWA with native only.** Rejected: violates #486 acceptance.
- **Phone as Arc `site_id` peer.** Rejected for v1 (decision 7).
- **FastAPI owns real-time client media.** Rejected: sidecar Hub (#221).
- **Mandatory centralized cloud Hub.** Rejected: self-hostable Hub required.
- **Skip leases; long-lived PTT flag.** Rejected: #521 / #221 fail-safe rules.

## Consequences

- #523 and #526 may start; #524–#541 follow their issue dependencies.
- Command Hub lands as a **#221 modular sidecar**, not in the core callback path.
- Glossary **ARC Command** entry reflects accepted product (see `GLOSSARY.md`).
- `arc_enabled` default, core, and `web/dist` behavior unchanged until implementation PRs.

## Related

- [Proposed Watch session ownership and transmit](0020-arc-command-watch-session-ownership-and-transmit.md) ([#576](https://github.com/gmisner/moreopenrepeater/issues/576))
