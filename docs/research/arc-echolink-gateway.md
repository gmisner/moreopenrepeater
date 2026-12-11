# Arc ↔ EchoLink gateway (research + scaffold plan)

Status: **phases 0–6 complete** under
[#393](https://github.com/gmisner/moreopenrepeater/issues/393) /
[ADR 0012](../adr/0012-arc-legacy-gateway-profiles.md). Lab + optional link
mirror + operator UI + opt-in dedicated `set_arc_echolink` LinkAudio in-tree;
**default off**. Background: [echolink.md](echolink.md).

## Why

EchoLink remains widely used. Arc should reach it through a **translate-only
OpenArc profile**, without copying GPL `chan_echolink` / SvxLink into the
OpenArc reference, and without letting EchoLink own local PTT.

## Placement (v1 preference)

Prefer the path already recommended in [echolink.md](echolink.md): enable
`chan_echolink` in the ASL sidecar MOR already runs, and treat EchoLink as
another app_rpt link for reach. The Arc gateway is the **OpenArc face** that
maps Arc media/control toward that world — not a second full EchoLink stack.

```text
  Arc peer/session  <-->  gateway adapter  <-->  ASL EchoLink / USRP+AMI path
       Noise/media              translate              dedicated LinkAudio slot
                                                         |
                                                       core
```

- Optional API-side module; **disabled by default**
- Lab uses the shared Arc↔USRP translate (`api.arc_usrp_lab`) as an ASL-shaped
  face — same packet mapping as AllStar/DMR labs
- **Dedicated `LinkAudio` bus** when wired (ADR 0012)
- GMRS refuse; DTMF-from-foreign-net **off** by default (ADR 0011)
- Translate only; **never own PTT or GPIO**
- Native Python EchoLink client remains a **non-goal for v1**

## Phased delivery

| Phase | Deliverable | State |
| --- | --- | --- |
| 0 | This research note | Done |
| 1 | Config flag + status API (`arc_echolink_gateway_*`, default off) | Done |
| 2 | Lab translate against localhost faces (no RF) | Done (`start_lab`) |
| 3 | KEYUP/media; GMRS refuse; path-death unkey | Done |
| 4 | Connect/disconnect mapping (audited; no blind DTMF macros) | Done (`arc_echolink_link_mirror`) |
| 5 | Operator docs + dashboard live card | Done (Arc page + this note) |
| 6 | Dedicated `LinkAudio` (`set_arc_echolink`, node `arc-echolink`) | Done (opt-in attach) |
| 7 | Config auto-attach mixer slot when enabled | Done (`reconcile_gateway_link_audio`) |
| 8 | Config USRP lab auto-bind from endpoints | Done (`reconcile_gateway_labs` / ADR [0013](../adr/0013-arc-gateway-lab-autobind.md); empty = off) |

### Link mirror notes (phase 4)

- Arc `link.connect` / `link.disconnect` → injected ASL client for **EchoLink
  node numbers only** (7 digits starting with `3`).
- Optional `arc_echolink_talkgroup_map`. `disconnect_all` off unless
  `arc_echolink_allow_disconnect_all`.
- **Never** `rpt fun` / DTMF macros from Arc. Gateway does not open AMI itself.

## Non-goals

- Normative GSM 06.10 on the Arc face
- Shipping EchoLink directory credentials in Arc contracts
- SvxLink as a second repeater controller
- Shipping enabled by default
- Production dedicated-bus wiring in this phase

## Cross-links

- AllStar twin: [arc-allstar-gateway.md](arc-allstar-gateway.md)
- DMR twin: [arc-dmr-gateway.md](arc-dmr-gateway.md)
- Threat model: [arc-threat-model.md](arc-threat-model.md)
