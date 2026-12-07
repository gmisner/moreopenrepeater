# Arc ↔ DMR gateway (research + scaffold plan)

Status: **phase 1 stub** under
[#393](https://github.com/gmisner/moreopenrepeater/issues/393) /
[ADR 0012](../adr/0012-arc-legacy-gateway-profiles.md). Config + status only;
**default off**. Parent DMR path: [ADR 0004](../adr/0004-dmr-dvswitch-bridge.md),
[dmr.md](../dmr.md).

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

## Phased delivery

| Phase | Deliverable | State |
| --- | --- | --- |
| 0 | This research note | Done |
| 1 | Config flag + status API (`arc_dmr_gateway_*`, default off) | Done |
| 2 | Lab: Arc ↔ USRP loop toward DVSwitch ports (no RF) | Deferred |
| 3 | KEYUP/media both ways; GMRS refuse; path-death unkey | Deferred |
| 4 | Talkgroup / network connect mapping (audited) | Deferred |
| 5 | Operator docs + dashboard row | Deferred |

## Non-goals

- Native AMBE encode/decode in the OpenArc reference
- Commercial/public-safety DMR RF until a later decision (ADR 0004)
- Shipping enabled by default

## Cross-links

- AllStar twin: [arc-allstar-gateway.md](arc-allstar-gateway.md)
- EchoLink twin: [arc-echolink-gateway.md](arc-echolink-gateway.md)
- Threat model: [arc-threat-model.md](arc-threat-model.md)
