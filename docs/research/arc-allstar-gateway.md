# Arc ↔ AllStar gateway (research + scaffold plan)

Status: **research / scaffold plan** — stage 6 under
[#393](https://github.com/gmisner/moreopenrepeater/issues/393). No production
Arc↔AllStar adapter module exists yet. Parent ADRs:
[0010](../adr/0010-arc-inter-repeater-protocol.md),
[0011](../adr/0011-arc-operations-and-placement.md).

## Why

AllStar remains the installed-base mesh. Arc is the native OEM-friendly
interconnect. A **gateway** keeps world reach without making IAX2/app_rpt
normative for OpenArc, and without folding Asterisk PTT policy into the MOR
core.

## Placement

Separate **optional** module (same class as today’s AllStar link service and
Arc peer module). Suggested shape when scaffolded:

```text
  Arc peer/session  <-->  gateway adapter  <-->  existing AllStar path
       Noise/media              translate              USRP + AMI
                                                         |
                                                      LinkAudio
                                                         |
                                                       core
```

- Lives API-side (or a thin sidecar), **disabled by default**
- Speaks Arc on one face; reuses MOR’s existing AllStar USRP/AMI integration
  on the other ([docs/allstar.md](../allstar.md), `AllStarAudio` / USRP)
- Feeds the core only via `link_event` / `RemoteKeyed` / `LinkAudio` —
  **translate only; never own PTT or GPIO**

## Translate-only contract

| Direction | Behavior |
| --- | --- |
| Arc KEYUP/END + media | Map to AllStar USRP keyup/audio toward the node |
| AllStar USRP keyup/audio | Map to Arc KEYUP/END + Opus/LPCM toward Arc peer |
| Arc `link.*` / `tg.*` | Best-effort map to AMI `rpt` connect/monitor semantics where safe |
| Path death / auth fail | Unkey grant on both faces; never stick RF |

The gateway host sees **plaintext** (Arc AEAD ends at the adapter). Document
that trust break; do not claim end-to-end Arc confidentiality through AllStar
([arc-threat-model.md](arc-threat-model.md)).

## Patterns to reuse (existing AllStar module)

- **USRP edge:** 20 ms UDP frames, keyup flag, same on-box edge DVSwitch uses —
  already how ASL talks to the controller
- **LinkAudio:** soft-limited RX into the core mixer; TX from the repeated bus
- **AMI:** link state / dial macros — keep DTMF-from-foreign-net **off** by
  default (ADR 0011)
- **GMRS refuse:** if local service class refuses Arc voice, gateway must not
  open an AllStar voice path either

Do **not** copy GPL `app_rpt` / `chan_echolink` into an OpenArc reference
library. The gateway may **call** a running ASL sidecar the same way MOR does
today.

## Non-goals

- Replacing AllStar for clubs that only want IAX2
- Making Asterisk the Arc control plane or Arc site CA
- Decrypting SFU / cloud mixer that owns PTT
- Normative GSM 06.10 or AMBE on the Arc face
- Shipping the gateway enabled by default
- Claiming OpenArc Certified status for “Arc via AllStar” without a frozen
  conformance profile (deferred — [arc-oem-kit-outline.md](arc-oem-kit-outline.md))

## Phased delivery

| Phase | Deliverable | State |
| --- | --- | --- |
| 0 | This research note | Now |
| 1 | Config facet stub + status API (`arc_allstar_gateway_*`, default off) | Done (config + `GET /api/arc` → `allstar_gateway`) |
| 2 | Lab: Arc localhost peer ↔ gateway ↔ ASL USRP loop (no RF) | Deferred |
| 3 | Map KEYUP/media both ways; GMRS refuse; unkey-on-path-death tests | Deferred |
| 4 | Optional AMI connect/disconnect mirroring (macros audited) | Deferred |
| 5 | Operator docs + dashboard row | Deferred |

Exit gate for any implementation PR: radio-safety checklist (no GPIO ownership,
TOT/ID remain local, simulated validation before live RF).

## Open questions (maintainer)

1. One shared `LinkAudio` bus vs a dedicated gateway bus mixed in the core?
2. Should the gateway be in-tree MOR-only, or an OpenArc “profile” others reimplement?
3. Priority vs Arc↔DMR / Arc↔EchoLink adapters (same translate-only pattern)?

## Cross-links

- AllStar ops: [allstar.md](../allstar.md)
- Arc contracts: [arc.md](../contracts/arc.md)
- OEM kit: [arc-oem-kit-outline.md](arc-oem-kit-outline.md)
