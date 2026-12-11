# Arc ↔ DMR gateway (research + scaffold plan)

Status: **phases 0–6 complete** under
[#393](https://github.com/gmisner/moreopenrepeater/issues/393) /
[ADR 0012](../adr/0012-arc-legacy-gateway-profiles.md). Lab + optional link
mirror + operator UI + opt-in dedicated `set_arc_dmr_gw` LinkAudio in-tree;
**default off**. Parent DMR path:
[ADR 0004](../adr/0004-dmr-dvswitch-bridge.md), [dmr.md](../dmr.md).

## Why

DMR (BrandMeister / TGIF / etc. via DVSwitch) is a major installed-base mesh.
An **OpenArc gateway profile** keeps Arc as the OEM face while translating to
the existing DVSwitch USRP edge — without making AMBE or HomeBrew normative
for OpenArc, and without folding DMR PTT policy into the MOR core.

## Placement

```text
  Arc peer/session  <-->  gateway adapter  <-->  DVSwitch USRP (Analog_Bridge)
       Noise/media              translate              dedicated LinkAudio slot
                                                         |
                                                       core
```

- Optional API-side module; **disabled by default**
- Reuses MOR’s DVSwitch USRP integration (ADR 0004) on the foreign face
- **Dedicated `LinkAudio` bus** when wired (ADR 0012) — not the shared Arc peer bus
- Translate only; **never own PTT or GPIO**
- Shared lab helper: `api.arc_usrp_lab.UsrpTranslateLab`
- Shared link mirror: `api.arc_link_mirror.ArcLinkMirror`

## Phased delivery

| Phase | Deliverable | State |
| --- | --- | --- |
| 0 | This research note | Done |
| 1 | Config flag + status API (`arc_dmr_gateway_*`, default off) | Done |
| 2 | Lab: Arc ↔ USRP loop toward DVSwitch-shaped ports (no RF) | Done (`start_lab`) |
| 3 | KEYUP/media both ways; GMRS refuse; path-death unkey | Done |
| 4 | Talkgroup / network connect mapping (audited) | Done (`arc_dmr_link_mirror`) |
| 5 | Operator docs + dashboard row | Done (`docs/dmr.md`, Arc live card) |
| 6 | Dedicated `LinkAudio` (`set_arc_dmr_gw`, node `arc-dmr`) | Done (opt-in; not production `set_dmr`) |
| 7 | Config auto-attach mixer slot when enabled | Done (`reconcile_gateway_link_audio`; not production `set_dmr`) |
| 8 | Config USRP lab auto-bind from endpoints | Done (`reconcile_gateway_labs` / ADR [0013](../adr/0013-arc-gateway-lab-autobind.md); empty = off) |

### Link mirror notes (phase 4)

- Arc `link.connect` / `link.disconnect` → injected DMR client `connect_target` /
  `disconnect_target` (talkgroup digits; optional `arc_dmr_talkgroup_map`).
- `link.disconnect_all` refused unless `arc_dmr_allow_disconnect_all`.
- GMRS refused. Gateway does not open DVSwitch by itself.

## Non-goals

- Native AMBE encode/decode in the OpenArc reference
- Commercial/public-safety DMR RF until a later decision (ADR 0004)
- Shipping enabled by default
- Sharing production `set_dmr` / Analog_Bridge with the Arc gateway bus

## Cross-links

- AllStar twin: [arc-allstar-gateway.md](arc-allstar-gateway.md)
- EchoLink twin: [arc-echolink-gateway.md](arc-echolink-gateway.md)
- Threat model: [arc-threat-model.md](arc-threat-model.md)
