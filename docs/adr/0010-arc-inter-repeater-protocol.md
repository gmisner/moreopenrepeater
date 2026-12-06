# ADR 0010: Arc inter-repeater protocol (native peer mesh, OEM path)

Status: **accepted** (2026-03-03, issue #393, parent #221). Design
accepted; nothing is built yet. No transmitter, audio path, or production
default changes until a later implementation PR passes the usual radio-safety
gates.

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

## Decisions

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
   mTLS/X.509 remains an optional enterprise profile later, not the baseline.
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
10. **GMRS.** Refuse Arc **voice** interconnect when GMRS mode is on (same
    cautious reading as `docs/gmrs.md`). Telemetry/presence policy stays in
    the threat-model follow-up; voice link stays off.
11. **Repository.** Develop in **moreopenrepeater** through a LAN spike.
    Extract **OpenArc** (spec + conformance + reference library) to a
    separate repo when outsiders need Arc without MOR.
12. **Signaling body.** **CBOR** on the wire for control/presence/telemetry;
    JSON allowed in debug builds and fixtures. Align field names with Stage 2
    contract header ideas (`schema_version`, `message_id`, `correlation_id`,
    `boot_id`, `seq`).
13. **Staging under #221.** Next: draft contracts → LAN spike (simulated,
    then bench) → outbound relay spike → conformance harness v0 → optional
    gateways. No live deployment or core extraction of Arc without a further
    maintainer-approved implementation PR.

## Draft wire shape

Informative; field widths may tighten in contracts without reopening this
ADR’s product decisions. Details: research memo §2b.

- 16-byte common UDP header: `ARC1`, version, plane, flags (`keyup`/`end`/
  `encrypted`), `seq`, `session_id`
- Media subheader + Opus/PCM payload (no JSON/CBOR on the audio path)
- Control/presence/telemetry: length-prefixed CBOR body

## Non-goals (v1)

- Replacing AllStar, EchoLink, or DMR masters for installed-base reach
- Normative AMBE/GSM
- Cloud-owned PTT
- General OTA encrypted voice on Part 97/95
- Splitting the OpenArc repo before a proven spike
- Shipping Arc enabled by default on production repeaters
- Meshtastic as the voice path (optional telemetry gateway only, later)

## Decision checklist

Accepted 2026-03-03 (maintainer):

- [x] Name trio (Arc / OpenArc / MOR Arc)
- [x] Noise XX (+ optional IK); not mTLS-first
- [x] Opus NB baseline + LPCM LAN optional
- [x] Outbound-first NAT + ciphertext-only relay
- [x] IP encrypt on / RF obscure off for amateur & GMRS
- [x] GMRS voice interconnect refused
- [x] Stay-in-MOR until spike, then OpenArc extract
- [x] CBOR on wire for signaling (JSON debug)

Operational follow-ups (placement, ids, mixing, DTMF, directory, etc.) are
accepted in [ADR 0011](0011-arc-operations-and-placement.md).

Still deferred after 0011: public OpenArc CA ownership, multi-path ICE,
reference-lib license text, conformance suite cases, gateway module order.
Meshtastic telemetry bridge (non-goal for voice) and vetted Noise library
picks are tracked in research notes under `docs/research/arc-*-*.md` (#393).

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
- **Hawk / OpenHawk as protocol name.** Rejected in favor of Arc (flow);
  Hawk reserved as a possible later network/relay brand, not the wire id.

## Consequences

- Contracts and a LAN spike may proceed under #393 without re-litigating the
  decisions above.
- AllStar/DMR/EchoLink/APRS work continues in parallel; Arc does not block
  #221 modularization.
- This acceptance is **not** permission to change live RF behavior; that
  needs a later implementation PR with tests and explicit hardware vs
  simulated validation.
