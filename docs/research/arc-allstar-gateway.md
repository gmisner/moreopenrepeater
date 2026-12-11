# Arc ↔ AllStar gateway (research + scaffold plan)

Status: **phases 0–6 complete** (lab + AMI + UI + dedicated LinkAudio attach) under
[#393](https://github.com/gmisner/moreopenrepeater/issues/393).
Localhost Arc↔USRP translate, audited AMI `ilink` mirroring, and opt-in
`attach_link_audio` → `set_arc_allstar` are in-tree (`api.arc_allstar_gateway`),
**default off**. Classic ASL `set_link` / `AllStarAudio` unchanged.
Parent ADRs: [0010](../adr/0010-arc-inter-repeater-protocol.md),
[0011](../adr/0011-arc-operations-and-placement.md),
[0012](../adr/0012-arc-legacy-gateway-profiles.md). Operator notes:
[allstar.md](../allstar.md#arc--allstar-gateway-optional).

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
| 0 | This research note | Done |
| 1 | Config facet stub + status API (`arc_allstar_gateway_*`, default off) | Done (config + `GET /api/arc` → `allstar_gateway`) |
| 2 | Lab: Arc localhost peer ↔ gateway ↔ ASL USRP loop (no RF) | Done (`start_lab`, `spikes/arc_allstar_gateway_lab.py`) |
| 3 | Map KEYUP/media both ways; GMRS refuse; unkey-on-path-death tests | Done (`arc_allstar_translate`, `tests/api/test_arc_allstar_gateway.py`) |
| 4 | Optional AMI connect/disconnect mirroring (macros audited) | Done (`arc_allstar_ami`, `arc_allstar_ami_mirror` default off; no `rpt fun`) |
| 5 | Operator docs + dashboard row | Done (`docs/allstar.md`, Arc page live card + Optional bridges) |
| 6 | Dedicated `LinkAudio` (`set_arc_allstar`, node `arc-allstar`) | Done (opt-in `attach_link_audio`; never shared Arc peer bus) |
| 7 | Config auto-attach mixer slot when enabled | Done (`ArcModule.reconcile_gateway_link_audio`) |
| 8 | Config USRP lab auto-bind from endpoints | Done (`reconcile_gateway_labs` / ADR [0013](../adr/0013-arc-gateway-lab-autobind.md); empty = off) |

### AMI mirror notes (phase 4)

- Arc `link.connect` / `link.disconnect` → AMI `ilink` 3|2|1 via injected
  `NodeLinkClient` (or lab fake). Talkgroup id maps to ASL node digits
  (optional `arc_allstar_ami_talkgroup_map`).
- `link.disconnect_all` refused unless `arc_allstar_ami_allow_disconnect_all`.
- GMRS refused at the adapter. **Never** `rpt fun` / DTMF macros from Arc.
- Gateway does not open AMI itself — caller attaches a client.

### Lab notes (phases 2–3)

- Translate face uses **LPCM16 @ 8 kHz / 20 ms** so Arc payload size matches
  USRP `FRAME_BYTES` (Opus on the Arc face stays deferred).
- `path_death()` emits USRP unkey + Arc `END` when either face was keyed.
- `gmrs_mode` → `wanted()` false / `start_lab` raises `gmrs_voice_refused`.
- Phase 6: `attach_link_audio(service)` (or `start_lab(..., service=…)`) wires
  a dedicated mixer slot; path death / stop unkeys `RemoteKeyed("arc-allstar")`.
  Still never owns GPIO/PTT. Classic ASL keeps `set_link`.

### Operator notes (phase 5)

- Dashboard: Arc → live **AllStar gateway** card when enabled; settings under
  **Optional bridges**.
- Flags stay default off: `arc_allstar_gateway_enabled`,
  `arc_allstar_ami_mirror`, `arc_allstar_ami_allow_disconnect_all`.
- Lab spikes: `spikes/arc_allstar_gateway_lab.py`,
  `spikes/arc_remote_peer_hold.py` (KEYUP counter while session stays up).

Exit gate for any implementation PR: radio-safety checklist (no GPIO ownership,
TOT/ID remain local, simulated validation before live RF).

## Maintainer decisions (2026-12-06 → ADR 0012)

1. **Dedicated `LinkAudio` bus** for this gateway when production wiring lands
   (not the shared Arc peer mixer).
2. **OpenArc gateway profile** — informative translate-only profile others may
   reimplement; MOR implements first.
3. **Next adapters:** Arc↔DMR and Arc↔EchoLink scaffolds in parallel
   ([arc-dmr-gateway.md](arc-dmr-gateway.md),
   [arc-echolink-gateway.md](arc-echolink-gateway.md)).

## Cross-links

- ADR: [0012-arc-legacy-gateway-profiles.md](../adr/0012-arc-legacy-gateway-profiles.md),
  [0013-arc-gateway-lab-autobind.md](../adr/0013-arc-gateway-lab-autobind.md)
- AllStar ops: [allstar.md](../allstar.md)
- Arc contracts: [arc.md](../contracts/arc.md)
- OEM kit: [arc-oem-kit-outline.md](arc-oem-kit-outline.md)
