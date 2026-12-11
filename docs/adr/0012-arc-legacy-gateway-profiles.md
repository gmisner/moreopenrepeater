# ADR 0012: Arc legacy gateways — dedicated buses + OpenArc profiles

Status: **accepted** (2026-12-06, issue #393, extends ADR 0010 / 0011).
Maintainer decisions recorded after AllStar gateway phases 0–5 landed.

## Context

The Arc↔AllStar gateway is in-tree through phase 5 (lab translate, optional AMI
mirror, operator UI) and remains **default off**. Open questions were how to
mix gateway audio into the core, whether adapters are MOR-only or reusable
OpenArc profiles, and what to build next.

## Decisions

1. **Dedicated `LinkAudio` bus per legacy gateway** when production wiring
   lands. Do not fold AllStar/DMR/EchoLink gateway RX into the shared native
   Arc peer bus. Isolation matches ADR 0004’s DMR slot beside AllStar. Native
   Arc peers keep the combined Arc RX path from ADR 0011.
2. **OpenArc gateway profiles.** Each Arc↔legacy adapter is documented as a
   versioned **translate-only profile** (informative for OEM kits): Arc face
   + foreign face mapping, GMRS refuse, no GPIO/PTT ownership, no GPL
   `app_rpt` / `chan_echolink` in the OpenArc reference. MOR implements first;
   others may reimplement against the profile + conformance cases.
3. **Next adapters: Arc↔DMR and Arc↔EchoLink** (scaffold in parallel with
   AllStar). AllStar production `LinkAudio` wiring stays deferred until a
   dedicated-bus PR; DMR reuses DVSwitch USRP patterns (ADR 0004); EchoLink
   prefers the existing ASL `chan_echolink` path for reach, with Arc translate
   as the OpenArc face (native Python EchoLink remains non-goal for v1).

## Consequences

- Phase-1 stubs: `arc_dmr_gateway_enabled`, `arc_echolink_gateway_enabled`
  (default false) + status under `GET /api/arc`.
- Research notes: [arc-dmr-gateway.md](../research/arc-dmr-gateway.md),
  [arc-echolink-gateway.md](../research/arc-echolink-gateway.md),
  updated [arc-allstar-gateway.md](../research/arc-allstar-gateway.md).
- Radio safety unchanged: local TOT/ID/PTT stay in the core; gateway host sees
  plaintext where AEAD ends ([arc-threat-model.md](../research/arc-threat-model.md)).
- Dedicated buses land as opt-in `attach_link_audio` / `set_arc_allstar` /
  `set_arc_dmr_gw` / `set_arc_echolink` (never `set_arc`); gateways stay default
  off. Classic AllStar (`set_link`) and DVSwitch (`set_dmr`) slots unchanged.
- Lab USRP auto-bind from config endpoints is ADR
  [0013](0013-arc-gateway-lab-autobind.md).

## Non-goals

- Shipping any gateway enabled by default
- Claiming OpenArc Certified for a gateway profile without a frozen suite
- Moving EchoLink directory/auth secrets into Arc contracts
