# ADR 0017: ARC Command — iPhone and iPad operator clients

Status: **Proposed** (issue [#522](https://github.com/gmisner/moreopenrepeater/issues/522),
parent epic [#521](https://github.com/gmisner/moreopenrepeater/issues/521)).
**No production code, wire changes, or live RF behavior** until maintainer
approval of this ADR and follow-on contract ADR(s) (e.g. [#523](https://github.com/gmisner/moreopenrepeater/issues/523)).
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
status, **Listen live** receive-only, Arc read-only status, hub Sites). That
path is **maintainer-chosen and verified**; ARC Command must **not** replace
or regress it.

**Arc** (ADRs [0010](0010-arc-inter-repeater-protocol.md)–[0016](0016-openarc-oem-kit-legal.md))
is the **site-to-site** interconnect between repeaters: Noise XX site identity,
`ARC1` media, CBOR control, optional `ARCR` relay. Contracts live in
[arc.md](../contracts/arc.md). The Arc module remains **optional and
disabled by default**; local repeating, ID, TOT, and PTT authority stay in the
**RepeaterController** / core (#221 invariants).

This ADR compares client-shell and connectivity options, records costs and
migration, and lists **open decisions** for maintainer approval. It does **not**
select a final stack or invent normative client APIs (that is #523).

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
| TX from phone | **Not** a v1 goal for #486; no GPIO/PTT ownership |
| Docs | [mobile-operator-client.md](../research/mobile-operator-client.md), [dashboard-ui.md](../agents/dashboard-ui.md) |

### #221 / modular safety (applies to any mobile TX)

- Core continues repeating with API/dashboard down.
- Optional modules (including future mobile command adapter) must not block
  real-time audio/PTT paths.
- Stale or replayed remote TX commands must fail closed; crash or disconnect
  must **unkey** (epic #521 acceptance).

## Product scope (#521) vs preservation (#486)

| Must preserve (non-negotiable) | ARC Command may add (after approval + contracts) |
| --- | --- |
| PWA install path and dashboard Listen | Native/hybrid **optional** operator UX |
| Autonomous local repeater behavior | Authorized **remote** PTT **requests** mediated by core |
| Existing API auth and roles | Scoped **leases** / grants with expiry (shape: #523) |
| Arc as optional site-to-site module | Handset **view** of Arc topology/state via API, not necessarily Arc wire |

## Radio safety and RF policy (normative for this ADR)

These inherit ADR 0010/0011 and #221; they constrain any future implementation:

1. **PTT authority** remains the **core** only. Handsets send **requests**;
   the core grants, denies, arbitrates, and applies TOT/ID/GMRS policy.
2. **No direct GPIO / CM108 / serial PTT** from iOS clients.
3. **No confirmed TX UI** until the server returns an **authoritative grant**
   (epic #521); GPIO write is never proof of RF (#221 observability rule).
4. **No live RF validation** from this ADR or from client app work until
   maintainer approval **and** documented bench tests (weak network + crash
   paths).
5. **Arc site keys** are **repeater-site** credentials. Handsets use
   **operator/service identity** via HTTPS (and future versioned client
   contracts), not impersonation of `site_id` on `ARC1` unless a later ADR
   explicitly defines a constrained client role (#523).
6. **Bridge / Part 97–95 policy** unchanged: mobile clients do not bypass
   GMRS refuse, `arc_accept_dtmf_from_link` defaults, or gateway translate
   boundaries ([arc-threat-model.md](../research/arc-threat-model.md)).

Analogous design (not built): core-mediated **leases** in
[ADR 0007](0007-shared-radio-lease.md) — useful pattern for heartbeat,
expiry, and revoke-on-voice-priority, not a mobile API yet.

## Architecture dimensions (comparison)

### A. Client shell: PWA vs hybrid vs native SwiftUI

| Option | Strengths | Weaknesses | Cost / distribution |
| --- | --- | --- | --- |
| **PWA (current #486)** | Single build with dashboard; auth/listen/Arc status today; no App Store gate | iOS background audio / PTT UX limits; WebKit lifecycle; scan/PTT polish capped | Low — ships with `web/dist` |
| **Capacitor / hybrid** | Reuse React; may ease push/background hooks | Still WebView audio/PTT ceiling; two packaging pipelines | Medium — store optional |
| **Native SwiftUI (+ shared SDK #524)** | Best background audio, Bluetooth, haptics, accessory PTT (#538), accessibility | Separate UI kit (#526), TestFlight/release (#541); dual maintenance with PWA | High — Apple dev program, review, device matrix |

**Proposed direction (not approved):** treat **PWA as the long-lived baseline**
(#486); pursue **SwiftUI ARC Command** as an **additive** product for dispatch
features PWA cannot meet (background RX, PTT grant UX, multi-tile iPad), with
shared **logic** extracted per #524 only after #523 contracts exist.

### B. Connectivity: MOR command API vs direct Arc from the handset

| Option | Fit | Risks |
| --- | --- | --- |
| **HTTPS (+ WebSocket) to site API** | Matches existing auth, hub, listen; core can enforce leases | Requires new **versioned client contracts** (#523); must stay non-blocking for core |
| **Direct UDP Arc (`ARC1`) on phone** | Theoretically peers with sites | Breaks site-key trust model; exposes Noise keys on handset; NAT/relay complexity; **not recommended** without new ADR |
| **Dedicated command gateway** (sidecar or API module) | Could terminate Arc toward many sites while presenting one client API | Extra moving part; must not own PTT; needs explicit ADR if pursued |

**Proposed direction (not approved):** **site-attached command path** —
handset → TLS → MOR API (future command module) → core PTT arbitration.
Multi-site dispatch aggregates via **hub-style** or **explicit multi-profile**
connections (#525), not by making the phone an Arc `site_id` peer.

### C. Media and control planes (existing vs future)

| Plane | Shipped (informative) | ARC Command needs (contracted in #523, not here) |
| --- | --- | --- |
| **RX audio** | Listen WebSocket PCM (~100 ms frames), drop-behind | Multi-stream mix, scan, stereo split, Opus if bandwidth-bound |
| **Status / activity** | Dashboard WebSocket / polling | Channel directory, speaker identity, stale states |
| **TX control** | Desktop/dashboard gates only | `request` / `grant` / `deny` / `release`, busy, replay rejection |
| **Arc read** | `GET /api/arc` | Topology map (#536), peer health — still API-mediated |

Do not assume Arc **media** codecs (Opus NB/WB) map 1:1 to handset playout;
client media profile is an open decision (#523).

### D. Apple platform: background audio and PTT

Research items for device verification (not satisfied by this doc):

- **Background audio:** `UIBackgroundModes` `audio` + user-visible playback
  session; iOS may suspend silent streams — dispatch RX likely needs native
  shell or careful PWA limits.
- **PTT UX:** hold-to-talk, haptics, permit tone — native is stronger; any
  **Push-to-Talk entitlement** or **Intercom**-class capability requires
  Apple justification; treat as **unknown until spike** (#533, #530).
- **Bluetooth / accessories:** external PTT (#538) implies MFi or HID paths;
  deferred from release gate per #521.

### E. Identity and security

| Layer | Today | Target (proposal only) |
| --- | --- | --- |
| Operator login | Dashboard session / API tokens | Network profiles (#525), scoped roles |
| Site trust | Per-site TLS (Tailscale/LAN); hub tokens | Pinning optional; no site private keys on phone |
| TX authorization | Role gates on existing API | **Short-lived lease tokens**, heartbeat, revoke on disconnect (#521) |
| Arc site trust | Pinned pubkeys, deny-list (ADR 0011/0014) | Handsets **consume** trust via API metadata, not raw pubkey backup |

## Migration and coexistence

1. **Keep** PWA builds and [mobile-operator-client.md](../research/mobile-operator-client.md)
   install docs current.
2. **Add** ARC Command (if approved) as a **separate deliverable** (TestFlight /
   App Store or enterprise) calling the **same** backends — no requirement to
   uninstall the PWA.
3. **Avoid** duplicating config authority on the phone; full `RepeaterConfig`
   editing stays on dashboard/desktop unless a later issue explicitly scopes it.
4. Rollback: disable client feature flags / remove app; core and PWA unaffected.

## Test strategy (post-approval)

| Phase | What | Hardware |
| --- | --- | --- |
| Contract tests | Fake command service: grant/deny, stale token, replay (#523) | Simulated |
| Client UX | Directory, scan, TX panel state machine — **no RF** | Simulator + device |
| Audio | Background, Bluetooth, multi-stream CPU/battery | Physical iPhone/iPad matrix |
| RF / PTT end-to-end | Grant keys **only** live transmitter after bench plan | **Bench only** with maintainer sign-off |
| Regression | PWA login, Listen, autonomous repeater soak with API restart | Pi + phone |

Automated tests for **this ADR PR**: none required (docs-only). Future PRs
must report simulation vs bench explicitly per #221 / #521.

## Costs and staffing (order-of-magnitude)

| Item | Notes |
| --- | --- |
| PWA maintenance | Absorbed in dashboard CI (`npm run build` → `web/dist`) |
| Apple Developer + TestFlight | Required for native ARC Command distribution |
| Swift SDK + dual UI (#524–#528) | Epic #523–#541 — multi-PR; accessory/Watch (#538–#539) P2 |
| Security review | Client leases + token storage; align [arc-threat-model.md](../research/arc-threat-model.md) |
| Counsel | App Store privacy, recording disclaimers (epic: no recording by default) |

## Maintainer approval gate

Proceed to **#523** (client protocol contracts) and **#526** (UI kit) only after:

1. Maintainer accepts or edits this ADR (shell choice, API vs gateway, PWA
   coexistence).
2. Explicit **go/no-go** on native ARC Command vs PWA-only dispatch.
3. Documented **PTT grant model** alignment with core arbitration (ADR 0011).

Implementation PRs that touch TX, audio routing, or Arc module enablement
remain separate and require radio-safety checklist per AGENTS.md / #221.

## Open decisions (need maintainer input)

1. **Primary shell for ARC Command v1:** native SwiftUI vs hybrid vs extend PWA
   for dispatch — or phased (PWA listen + native PTT).
2. **Multi-site dispatch:** enhance **Hub** polling vs persistent multi-connection
   command session vs future centralized service (explicitly **not** chosen).
3. **Client media codec** on the wire to handsets (PCM vs Opus vs dual).
4. **Whether a sidecar “command gateway”** is in scope or the FastAPI process
   hosts the adapter (#221 modularization timing).
5. **Minimum iOS version** and **TestFlight vs LAN-only** distribution for
   early adopters.
6. **Recording / transcription:** epic default is off — confirm policy in App
   Store privacy labels.
7. **Direct Arc from handset:** default **no** — confirm or define exceptional
   OEM-only profile (#523).

## Considered options (summary)

- **Replace PWA with native only.** Rejected for this ADR: violates #486
  acceptance and removes zero-install operator path.
- **Phone as Arc `site_id` peer.** Rejected as default: confuses trust boundaries
  and key handling; revisit only via #523 if OEM demands it.
- **Phone keys local RF via BT to radio.** Out of scope: not MOR architecture;
  safety and regulatory risk.
- **Skip leases; long-lived “PTT enabled” flag.** Rejected: conflicts with #521
  fail-safe and #221 stale-command rules.

## Consequences

- Documentation and inventory can land under #522 without code.
- No change to `arc_enabled` default, core, or `web/dist` behavior in this PR.
- Follow-on work is sequenced: **#523** + **#526** after approval; implementation
  issues #524–#541 depend on their stated gates.
- Glossary may later add **ARC Command** as product name distinct from **Arc**
  protocol (GLOSSARY.md **Arc** entry unchanged).