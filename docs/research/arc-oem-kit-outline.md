# OpenArc OEM kit outline

Status: **research outline only** — stage 7 under
[#393](https://github.com/gmisner/moreopenrepeater/issues/393). No OEM offer,
cert mark registration, or reference-lib license text has been approved.
Commercial counsel must review before any public kit. Parent product decisions:
ADR [0010](../adr/0010-arc-inter-repeater-protocol.md) /
[0011](../adr/0011-arc-operations-and-placement.md). Proposed legal defaults:
ADR [0016](../adr/0016-openarc-oem-kit-legal.md).

This is not legal advice.

## Goals

Give radio manufacturers a versioned, certifiable interconnect without taking
GPL AllStar/EchoLink code into the reference stack, and without moving PTT/TOT/ID
off the local controller. MOR implements Arc first; **OpenArc** is the public
spec + suite + mark face when outsiders need Arc without the full MOR tree.

## Spec table of contents (draft)

1. Scope, non-goals, service classes (amateur / GMRS refuse / future commercial)
2. Radio-safety invariants (local PTT; relay never owns TX)
3. Planes: presence, control, media, telemetry
4. Wire: `ARC1` common header, media subheader, CBOR signaling
5. Codecs: Opus NB baseline; LPCM LAN optional; Opus WB profile
6. Authentication: Noise XX (+ optional IK); identity ≠ directory IP
7. Confidentiality: IP AEAD on; RF obscure off for Part 97/95 ([#220](https://github.com/gmisner/moreopenrepeater/issues/220))
8. NAT profiles: `direct`, `outbound`, `lan`, `gateway`
9. Relays: `ARCR` ciphertext-opaque; talkgroup fanout
10. Addressing: issued `u32` site / talkgroup ids
11. Versioning, degraded state, rate limits, observability
12. Gateway adapters (informative OpenArc profiles): translate only; dedicated
    LinkAudio per legacy net (ADR 0012) — AllStar / DMR / EchoLink
13. Conformance claim surface and certification process
14. Threat model summary → [arc-threat-model.md](arc-threat-model.md)

Normative field tables stay in `docs/contracts` / `contracts.arc` until an
OpenArc extract repo exists (ADR 0010 decision 11).

## Conformance claim surface

| Claim level | What it asserts | Where |
| --- | --- | --- |
| **v0** | Framing, GMRS refuse, CBOR, Noise AEAD, opaque ARCR, no core import of contracts | [arc-conformance-v0.md](arc-conformance-v0.md) — **landed** as harness, not OEM cert |
| **v1** (sketched) | IK round-trip, pin/fingerprint status, presence/TG/telemetry signal plane, two-site bench | [arc-conformance-v1.md](arc-conformance-v1.md) — **not** an OEM cert yet |
| **OEM cert** (deferred) | Frozen case IDs + interop against reference lib + safety gates on real hardware | Requires legal + trademark process |

v0/v1 harnesses grow stable case IDs so OEM kits can later cite them without
renaming. Passing pytest in MOR CI is **not** “OpenArc Certified.”

## “OpenArc Certified” mark (placeholder)

Working mark name: **OpenArc Certified** (alternate: Arc Certified — prefer
OpenArc if trademark search favors it).

Placeholder process (all deferred):

1. Applicant implements OpenArc wire + safety invariants
2. Runs published conformance suite (v1+); submits logs / CI artifact
3. Spot check / lab interop against reference lib (MOR or extracted)
4. License agreement for mark use; renew on major wire break
5. Public registry of certified devices (opt-in)

No registration filing, fee schedule, or logo assets exist yet.

## Reference library license options

Prefer licenses that OEMs can ship in firmware **without** GPL aggregation
from AllStar/app_rpt or EchoLink clean-room fog.

| Option | Fit | Notes |
| --- | --- | --- |
| **Apache-2.0** | Strong default | Patent grant language; common in embedded |
| **MIT** | Also fine | Smaller text; no explicit patent grant |
| **MPL-2.0** | File-level copyleft | Possible if we want fixes shared without infecting OEM apps |
| **Avoid: GPLv2/v3** | Poor OEM uptake | Do **not** copy AllStar / chan_echolink into the reference lib ([echolink.md](echolink.md)) |

Full MOR controller license stays as today; only the extractable protocol
library + conformance runner need the OEM-friendly choice. **Decision:
Apache-2.0 engineering default** in ADR [0016](../adr/0016-openarc-oem-kit-legal.md);
counsel still gates any public kit / mark filing.

## Optional hosted directory / relay

Protocol must work with private pins and a self-hosted relay (already true for
MOR Arc). Optional SaaS:

- Directory hints (prefer relay endpoints over raw IP publication — ADR 0011)
- Hosted `ARCR` relay (ciphertext-opaque)
- HTTPS admin via ordinary Web PKI (Let’s Encrypt); **not** Arc site identity

Non-goal: cloud-owned PTT. Hosted services failing must drop links, not stick RF.

## Legal / maintainer review gates

Do not publish an OEM kit, collect cert fees, or assert trademark rights until:

- [ ] Counsel reviews Part 97/95 encryption posture vs marketing claims (#220)
- [ ] Counsel reviews GMRS voice-refuse wording and cross-service bridges
- [ ] Trademark search + registration plan for “OpenArc Certified”
- [ ] Reference-lib license text chosen and CONTRIBUTING/NOTICE updated
- [ ] Conformance suite frozen at a numbered release (post v1 harness)
- [ ] Export / crypto classification checklist for Noise/AEAD distribution
- [ ] Maintainer approval to extract OpenArc repo (ADR 0010 gate)

## Phased delivery (engineering)

| Phase | Deliverable | State |
| --- | --- | --- |
| A | This outline + threat model | Research (this doc) |
| B | Conformance v1 case IDs + tests | Sketched / in progress under #393 |
| C | Spec markdown → versioned HTML/PDF | Deferred |
| D | Reference lib extract + license | Deferred (legal) |
| E | Mark + cert process | Deferred (legal) |
| F | Optional hosted directory/relay | Deferred product |

## Cross-links

- Product research: [custom-repeater-protocol.md](custom-repeater-protocol.md) §4
- Contracts: [arc.md](../contracts/arc.md)
- Threat model: [arc-threat-model.md](arc-threat-model.md)
