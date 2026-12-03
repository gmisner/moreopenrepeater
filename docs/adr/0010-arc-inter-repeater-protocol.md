# ADR 0010: Arc inter-repeater protocol (native peer mesh, OEM path)

Status: **proposed** (issue #393, parent #221). Design and discovery only.
Nothing here is built. No transmitter, audio path, or production default
changes until this ADR is accepted and a later implementation PR passes the
usual radio-safety gates.

Research context: [custom-repeater-protocol.md](../research/custom-repeater-protocol.md).

## Context

moreopenrepeater reaches other sites today by **borrowing ecosystems**:
AllStar (IAX2 + AMI + USRP), EchoLink (via Asterisk), DMR (DVSwitch + AMBE),
and APRS-IS (beacons/map). Those stay valuable for world reach. They are a
poor fit as the *native* multi-site story for MOR and for licensing an
interconnect to radio manufacturers: undocumented or GPL-heavy stacks,
royalty codecs, inbound-NAT pain, and PTT policy living outside the core.

The project wants a first-party **Arc** protocol: versioned site-to-site
presence, control, media, and telemetry; open codecs; mutual authentication;
outbound-friendly NAT; local PTT/TOT/ID ownership preserved. AllStar, EchoLink,
DMR, and APRS-IS remain **bridge modules**.

## Decisions (proposed — maintainer to confirm)

1. **Name.** Protocol: **Arc**. Optional public/OEM face: **OpenArc**.
   Product line in MOR: **MOR Arc**. Packet magic eye: `ARC1`.
2. **Scope.** Arc is an **optional integration module** (same class as
   AllStar/DMR). It does not replace those networks; gateways translate.
3. **Planes.** Separate on the wire: presence, control, media, telemetry.
   Voice never rides telemetry or presence.
4. **Not SIP.** Signaling is Arc methods (`link.connect`, `tg.join`, …), not
   INVITE/dial-plan. May reuse RTP-like framing ideas and ICE-like NAT
   techniques without adopting SIP.
5. **Media.** Baseline codec **Opus narrowband** (20 ms frames); optional
   LPCM 16-bit 8 kHz for `lan`. No normative AMBE or GSM 06.10.
6. **Authentication.** Mutual site identity via **Noise XX** (and optional
   **Noise IK** when the peer key is already known). Identity is a long-term
   site key/cert — **not** directory IP matching. Authorization (ACL,
   talkgroup, mode, service class) is separate from authentication.
7. **Confidentiality.** Encrypt the **IP backhaul** by default after
   handshake. Do **not** offer RF message-obscuring encryption for amateur or
   GMRS (47 CFR 97.113(a)(4), 95.1733(a)(3); see #220). `service_class` on
   the wire gates policy.
8. **NAT.** Profiles: `direct`, `outbound` (relay and/or hole-punch), `lan`,
   `gateway`. **Outbound-capable path is mandatory** for the public/OEM
   story; inbound-only must not be the sole option. Relays forward
   ciphertext only; they never own PTT.
9. **Radio safety (normative for OEMs).** Local repeating, ID, TOT, and safe
   PTT do not depend on Arc, a relay, a directory, FastAPI, or the dashboard.
   Path death or auth failure → drop link audio / unkey grant; never stick
   RF. Core remains the only PTT authority (link module produces
   `RemoteKeyed` / `link_event` like AllStar today).
10. **GMRS.** Default: refuse Arc **voice** interconnect when GMRS mode is
    on (same cautious reading as `docs/gmrs.md`). Telemetry/presence policy
    TBD in threat-model stage; voice link stays off.
11. **Repository.** Develop in **moreopenrepeater** through ADR acceptance
    and a LAN spike. Extract **OpenArc** (spec + conformance + reference
    library) to a separate repo when outsiders need Arc without MOR.
12. **Staging under #221.** Draft contracts → this ADR accepted → LAN spike
    (simulated, then bench) → outbound relay spike → conformance harness v0
    → optional gateways. No live deployment or core extraction of Arc without
    maintainer approval.

## Draft wire shape

Informative only; field widths may change before an accepted revision.
Details live in the research memo §2b:

- 16-byte common UDP header: `ARC1`, version, plane, flags (`keyup`/`end`/
  `encrypted`), `seq`, `session_id`
- Media subheader + Opus/PCM payload (no JSON on the audio path)
- Control/presence/telemetry: length-prefixed CBOR body (JSON allowed in
  debug builds), aligned with Stage 2 contract header ideas (`schema_version`,
  `message_id`, `correlation_id`, `boot_id`, `seq`)

## Non-goals (v1)

- Replacing AllStar, EchoLink, or DMR masters for installed-base reach
- Normative AMBE/GSM
- Cloud-owned PTT
- General OTA encrypted voice on Part 97/95
- Splitting the OpenArc repo before a proven spike
- Shipping Arc enabled by default on production repeaters

## Decision checklist (for maintainer)

Minimum to accept this ADR (or amend it):

- [ ] Confirm name trio (Arc / OpenArc / MOR Arc)
- [ ] Confirm Noise XX (+ optional IK) vs mTLS-first
- [ ] Confirm Opus NB baseline + LPCM LAN optional
- [ ] Confirm outbound-first NAT + ciphertext-only relay
- [ ] Confirm IP encrypt on / RF obscure off for amateur & GMRS
- [ ] Confirm GMRS voice interconnect remains refused
- [ ] Confirm stay-in-MOR until spike, then OpenArc extract
- [ ] Confirm CBOR-on-wire for signaling (vs JSON-only v0)

Deferred after acceptance (tracked on #393): CA ownership, revoke/rotate
detail, talkgroup id space, multi-path ICE, reference-lib license text,
conformance suite cases, gateway module order.

## Considered options

- **Native mesh is “just AllStar.”** Rejected for OEM licensing, GPL/sidecar
  weight, and PTT living in app_rpt.
- **SIP between repeaters.** Rejected: call model fights always-on links,
  talkgroups, and local TOT ownership; SIP remains autopatch-only in MOR.
- **USRP as the inter-site protocol.** Rejected: USRP is the on-box edge to
  sidecars (`src/link/usrp.py`), not a secured internet mesh.
- **Separate OpenArc repo immediately.** Rejected until the wire format and
  safety behavior are proven against MOR’s core; premature dual-repo cost.
- **Directory-IP trust (EchoLink-style).** Rejected: spoofable; Arc
  authenticates keys, directory only hints endpoints.

## Consequences

- Docs and #393 carry Arc as the working interconnect design; implementation
  waits on acceptance + spikes.
- AllStar/DMR/EchoLink/APRS work continues in parallel; Arc does not block
  #221 modularization.
- Accepting this ADR is **not** permission to change live RF behavior; that
  needs a later implementation PR with tests and explicit hardware vs
  simulated validation.
