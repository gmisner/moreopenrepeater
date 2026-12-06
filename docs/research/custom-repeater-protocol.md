# Arc (custom inter-repeater protocol): product research

Research date: 2026-03-02 (updated 2026-03-03: working name **Arc**;
[ADR 0010](../adr/0010-arc-inter-repeater-protocol.md) **accepted**, issue #393).
Question: looking at DMR, AllStar, APRS, and EchoLink, can moreopenrepeater
define its own inter-repeater protocol that is robust, feature-rich, and
licensable to radio manufacturers?

Primary sources for “what those networks actually are” live in this repo’s
existing research and operator docs:

- [echolink.md](echolink.md) (directory, GSM RTP, NAT, policy)
- [dmr.md](dmr.md) and [ADR 0004](../adr/0004-dmr-dvswitch-bridge.md) (masters, AMBE, USRP bridge)
- [allstar.md](../allstar.md) (IAX2 mesh, AMI control, USRP audio edge)
- [gmrs.md](../gmrs.md) (§95.1733 wireline linking caution)
- [core-only.md](../core-only.md) and AGENTS.md radio-safety invariants
- Hub Sites polling in [GLOSSARY.md](../../GLOSSARY.md) (HTTP status only; not voice)

Wire-format claims about EchoLink and DMR below follow those docs, not new
reverse engineering in this memo.

## TL;DR

**Yes — as a first-party interconnect standard that coexists with legacy
networks, not as a day-one replacement for them.**

Build a **versioned, openly documented peer protocol** whose value is the
*combination* of:

| Borrowed idea | From | In the new protocol |
| --- | --- | --- |
| Dialable sites / permanent links | AllStar | Site IDs + link modes (transceive / monitor) |
| Rooms / talkgroups | DMR | Named groups with join/leave and ACL |
| Presence + soft discovery | EchoLink directory | Presence plane (online, keyed, location, caps) |
| Position / status awareness | APRS | Telemetry objects (not voice) |
| Outbound-friendly NAT | DMR hotspot style | Prefer outbound + optional relay; avoid “must open inbound UDP” as the only path |
| Local radio ownership | MOR core today | PTT, TOT, ID, hang time never depend on the network |

**Do not** invent this as “MOR talking only to MOR over USRP.” A
manufacturer-facing product is a **spec + certification surface + reference
implementation**. moreopenrepeater becomes the first compliant controller;
OEMs implement the same contracts on their firmware.

**Do not** plan to obsolete AllStar / EchoLink / BrandMeister on day one.
Ship **gateways** into those meshes so operators keep world reach while the
native mesh grows.

## 1. Why “just build our own” is the right ambition (with bounds)

### What the four networks actually sell

They are not four codecs. They are four *ecosystems*:

1. **Directory and identity** — who is allowed on, how you find a peer.
2. **Media path** — codec, framing, keying, jitter behavior.
3. **Control path** — connect, disconnect, monitor, talkgroup join.
4. **Operational policy** — Part 97/95 norms, validation gates, network ToS.
5. **Installed base** — radios, apps, and operator muscle memory.

A custom protocol that only solves (2) fails OEM licensing. Manufacturers need
(1)–(4) documented, testable, and stable across versions. The installed base
(5) is why **bridges stay** forever as optional modules.

### What MOR already owns that OEMs will care about

From AGENTS.md and `docs/core-only.md`:

- Local repeating, IDs, timeout handling, and safe PTT must not depend on
  FastAPI, the dashboard, optional modules, or external services.
- Optional modules may request access only through scoped, expiring contracts.
- No blocking network/disk/logging on real-time audio/controller paths.
- GPIO writes alone do not prove RF transmission without feedback.

Those invariants are the product differentiator versus “Asterisk as the
repeater” and versus “cloud decides if the radio keys.” Any OEM license kit
should treat them as **normative**, not MOR-only folklore.

## 2. Capability targets (combined feature set)

**Working name: Arc** (protocol). Optional public/OEM face: **OpenArc**
(spec + certification mark) if bare “Arc” collides in search with unrelated
software ARC protocols. Product line under MOR can read **MOR Arc**.

### Planes (separate on the wire)

```text
  Presence / Directory     Control (signaling)     Media (audio)     Telemetry
  ----------------------   ---------------------   ---------------   ----------
  site online/offline      link / unlink           keyed frames      position
  capabilities             talkgroup join/leave    codec payload     status text
  soft endpoints           ACL / deny              comfort noise     map objects
  relay hints              hang / timeout hints    sequence/jitter   (not voice)
```

Keep planes separable so a manufacturer can ship:

- media+control only (cheap repeater link),
- +presence (mesh directory client),
- +telemetry (APRS-like without pretending to be APRS-IS).

### Must-have control semantics (AllStar ∩ DMR)

- Connect / disconnect / disconnect-all
- Transceive vs monitor
- Talkgroup (or “room”) join with optional static affiliation
- Remote keyed state with site id (same role as `RemoteKeyed` / `RPT_ALINKS` today)
- Explicit “link audio may key the transmitter” grant that the **local** core
  can always revoke (TOT, disable, GMRS mode, emergency stop)

### Must-have media properties

- Open, royalty-clear codec profile for the baseline profile (recommend **Opus
  in constrained narrowband/wideband modes**, with optional LPCM for LAN/VPN).
  Avoid making AMBE or GSM 06.10 normative — those are why EchoLink and DMR
  are hard to own and hard to license cleanly.
- Fixed frame duration (e.g. 20 ms) and sequence numbers; documented jitter
  buffer bounds.
- Keying carried in-band or as tightly coupled control events with
  correlation ids (align with existing `docs/contracts` header ideas).
- Clock independence: wall clock may jump; order by `boot_id` + `seq` as in
  Stage 2 contracts.

### Must-have presence (EchoLink-shaped, modernized)

- Site identity ≠ “IP address in a directory cache.”
- Mutual authentication (site certs or pre-shared device credentials issued by
  an operator/OEM CA). Directory IP matching alone is EchoLink’s weakness
  ([echolink.md](echolink.md)).
- Capability advertisement: codecs, talkgroups, Part 97 vs GMRS mode, whether
  wireline voice is allowed.
- Soft discovery: private directories (club/OEM) and optional public directory;
  offline/direct dial by configured endpoint still works with no directory.

### Must-have telemetry (APRS-shaped, not APRS)

- Position, frequency, tone/NAC, status, optional objects.
- Optional gateway *to* APRS-IS for amateur situational awareness — that is a
  **bridge module**, not the native format. Native telemetry stays versioned
  and schema’d so OEMs do not depend on APRS-IS uptime for linking.

### NAT and deployment profiles

| Profile | Intent | NAT approach |
| --- | --- | --- |
| `direct` | Two sites with reachable endpoints | UDP media + control after auth |
| `outbound` | CGNAT / consumer ISP (learn from DMR) | Both peers dial a relay or use hole-punch after signed rendezvous |
| `lan` | Campus / VPN mesh | LPCM or Opus; mDNS or static peers |
| `gateway` | Arc ↔ AllStar / EchoLink / DMR | Sidecar; never folds foreign PTT policy into the core |

Outbound-capable profiles are mandatory if OEMs sell into home-ISP deployments.
EchoLink’s “inbound UDP required for -R” is exactly what to avoid as the only
option ([echolink.md](echolink.md)).

## 2b. Draft wire shape (headers) — not yet an ADR

Status: **sketch for discussion**. Nothing in production speaks Arc. Numbers
and field widths can move before the ADR; the split between a tiny binary
**media** header and richer **signaling** messages should not.

Inspiration: USRP’s fixed 32-byte eye + seq + keyup layout in
[`src/link/usrp.py`](../../src/link/usrp.py), plus Stage 2
[`docs/contracts/schema/header.v1.json`](../contracts/schema/header.v1.json)
(`boot_id`, `seq`, `correlation_id`, `schema_version`). Arc is **not** USRP
and **not** SIP; it reuses the *ideas* (fixed media framing, ordered seq,
correlation).

### Common outer header (all UDP datagrams)

Every Arc UDP packet starts with the same 16-byte prefix so a receiver can
demux before parsing the rest:

```text
Offset  Size  Field
------  ----  -----
0       4     magic          "ARC1"   (ASCII; versioned eye)
4       1     header_version u8       1 for this sketch
5       1     plane          u8       1=media 2=control 3=presence 4=telemetry
6       2     flags          u16 BE   bit0 keyup  bit1 end  bit2 encrypted
                                      bit3 fragment  bit4 reliable-ack-req
8       4     seq            u32 BE   per (session_id, plane); wraps
12      4     session_id     u32 BE   negotiated at link setup (0 = none yet)
```

Total: **16 bytes**. Media adds a media subheader; other planes add a
length-prefixed CBOR (or JSON for debug builds) body.

### Media subheader + payload (plane = 1)

Follows the common header. Sized for 20 ms frames on the hot path — no JSON
in the audio loop.

```text
Offset  Size  Field
------  ----  -----
16      4     from_site_id   u32 BE   stable numeric id (directory maps → callsign)
20      4     talkgroup_id   u32 BE   0 = direct site-to-site leg
24      1     codec          u8       1=LPCM16_8k  2=Opus_nb  3=Opus_wb
25      1     frame_ms       u8       usually 20
26      2     payload_len    u16 BE   bytes following this subheader
28      4     ts_rtp_units   u32 BE   8 kHz or Opus clock; for jitter only
32      …     payload        Opus or PCM bytes
```

**Keying:** `flags.keyup` set on every voice frame while the *remote* wants
the link considered keyed; clear on a final header-only (or comfort) packet
with `flags.end`. Local core still decides whether that keys RF (TOT, GMRS
mode, disable). Same pattern USRP uses from the node (`keyup` then unkey).

Example (conceptual):

```text
ARC1 | v=1 plane=media | keyup | seq=1042 | session=0xA11CE001
from=27175 tg=0 codec=Opus_nb 20ms | 42 bytes opus...
```

### Control message (plane = 2) — body after common header

```text
16      2     body_len       u16 BE
18      …     body           CBOR map (JSON shown below for humans)
```

Body aligns with MOR contract headers where useful:

```json
{
  "schema_version": 1,
  "message_id": "01JQR…",
  "correlation_id": "01JQS…",
  "boot_id": "c0ffee12-…",
  "seq": 88,
  "from_site": "site_27175",
  "to_site": "site_1999",
  "service_class": "amateur",
  "method": "link.connect",
  "params": {
    "mode": "transceive",
    "talkgroup_id": 0,
    "media_offer": { "codecs": ["opus_nb", "lpcm16_8k"], "frame_ms": 20 }
  }
}
```

Other methods (illustrative): `link.disconnect`, `link.disconnect_all`,
`tg.join`, `tg.leave`, `session.hello`, `session.reject` (e.g. `reason:
"gmrs_wireline_forbidden"`), `keyed` (optional out-of-band if media flags
are not enough).

### Presence (plane = 3) and telemetry (plane = 4)

Same length-prefixed body pattern. Presence carries online/offline,
endpoints, capabilities, service class. Telemetry carries position,
frequency, tone/NAC, status — **not** voice. APRS-IS remains a bridge that
*consumes* telemetry, not the on-wire format.

### Session setup (before media)

1. Mutual auth (Noise XX or mTLS — ADR chooses).
2. `session.hello` / accept → `session_id`, agreed codec, talkgroup ACL.
3. Media UDP flows with that `session_id`; unknown session → drop (no PTT).
4. Path death or `link.disconnect` → local unkey; never leave RF keyed on
   silence alone without TOT.

### What this is not

- Not SIP/`INVITE` (no dial-plan, no PBX semantics).
- Not IAX2, not USRP eye `"USRP"` (gateways translate).
- Not a replacement for `docs/contracts` API↔core headers; Arc is
  **site↔site**. The core still sees `RemoteKeyed` / `link_event` from an
  Arc module the same way it does from AllStar today.

## 3. What not to copy

| Trap | Why |
| --- | --- |
| Undocumented proprietary wire formats | EchoLink has no public spec; clean-room cost and legal fog |
| Normative AMBE | Patent/licensing and DVSwitch dependency; ADR 0004 already rejected a native AMBE stack for MOR |
| Making Asterisk/app_rpt the protocol | GPL aggregation vs OEM firmware; MOR already treats ASL as a sidecar, not the controller ([GLOSSARY.md](../../GLOSSARY.md)) |
| Putting TOT/ID/PTT in the cloud | Violates radio-safety invariants; OEMs will reject or ship unsafe products |
| Replacing APRS-IS by forking APRS on-air | Different medium and community; bridge instead |
| GMRS wireline voice by default | `docs/gmrs.md` cautious reading of §95.1733(a)(8); protocol must carry a **service class** and refuse voice link when local policy says no |

## 4. Licensing model for manufacturers (engineering shape)

This is not legal advice. Commercial counsel must review before any OEM offer.

Recommended product split:

1. **Protocol specification** — versioned, public, change-controlled (RFC-like
   docs + JSON Schema / protobuf / CDDL for messages). Interop requires the
   spec, not MOR source.
2. **Conformance suite** — automated tests an OEM runs against their stack
   (media timing, auth, TOT refusal, GMRS refuse-link, talkgroup ACL).
3. **Trademark / certification mark** — “Arc Certified” / “OpenArc Certified”
   for devices that pass the suite. This is usually what OEMs actually pay for.
4. **Reference implementation** — moreopenrepeater’s link module under a
   license chosen for OEM uptake (often Apache-2.0 / MIT for the protocol
   library, with the full controller remaining under the project’s existing
   terms). Do **not** copy GPL EchoLink/AllStar code into the reference
   library ([echolink.md](echolink.md) GPL note).
5. **Optional hosted directory / relay** — SaaS for clubs and OEMs; protocol
   must work without it (private PKI + static peers).

Patent posture: prefer prior-art-safe designs (ICE-like NAT, Opus, mutual TLS
or Noise-based session keys). Do not depend on “we patented linking.”

## 5. Fit inside moreopenrepeater (#221)

Arc is an **optional integration module**, same class as AllStar / DMR /
APRS adapters:

```text
  RF users -- COS/PTT/audio -- RepeaterController (core)
                                    |
                         LinkAudio mixer (local policy)
                                    |
              +---------------------+---------------------+
              |                     |                     |
         AllStar USRP          DMR USRP              Arc media
         + AMI link svc        (DVSwitch)            + Arc control
              |                     |                     |
           IAX mesh             DMR masters          Arc peers/relays
```

- Core keeps `RemoteKeyed` / link presence via the existing link-event path
  (`link_event` / `link_sync` in core-only docs); Arc is another producer.
- Hub Sites HTTP polling stays for dashboard multi-site views; it is **not**
  the voice protocol.
- Stage order under #221: inventory → draft contracts → ADR (approval gate) →
  spike → module extraction. No live transmitter behavior change without
  maintainer approval (AGENTS.md).

## 6. Staged delivery (investigation → OEM-ready)

Discovery and draft contracts may proceed without further approval; **ADR and
transport choices need maintainer sign-off** before irreversible picks.

| Stage | Deliverable | Exit gate |
| --- | --- | --- |
| 0 | This research memo + tracking issue | Done → #393 |
| 1 | Threat model + regulatory matrix (Part 97 / Part 95 / export) | Written limits on encryption, GMRS, cross-service bridges |
| 2 | Draft message contracts (presence, control, media headers, telemetry) under `docs/contracts` | `contracts.arc` + [arc.md](../contracts/arc.md); no production import yet |
| 3 | ADR 0010: Arc as optional module; codec profile; NAT profiles; non-goals | **Accepted** 2026-03-03 |
| 4 | LAN spike: two cores, Opus/LPCM, mutual auth, TOT still local | Loopback + Noise/AEAD spikes on `main`; no production default |
| 5 | Outbound relay spike + conformance harness v0 | Relay spike on `main`; harness v0 in [arc-conformance-v0.md](arc-conformance-v0.md) |
| 5a | Operator UI research mockups (mesh list + geo node map) | `docs/research/arc-*-mockup.html` (not production dashboard) |
| 6 | Gateway adapters (Arc↔AllStar / Arc↔DMR) as separate modules | World reach without native mesh scale |
| 7 | OEM kit: spec PDF/site, conformance suite, reference lib license, cert process | Commercial/legal review |

## 7. Open decisions

Resolved in ADR 0010 (accepted): Arc/OpenArc/MOR Arc; Noise XX(+IK); Opus NB
+ LPCM LAN; outbound-first NAT; IP encrypt / RF clear for amateur&GMRS; GMRS
voice refused; stay in MOR until spike; CBOR on wire.

Accepted in [ADR 0011](../adr/0011-arc-operations-and-placement.md): module
placement, u32 issued ids, TOFU/club CA, versioning, degraded state, local
mix + relay fanout, DTMF default block, private directory, rate limits.
Scaffold: config facet + `api.arc_module` (disabled by default). Peer path:
UDP + spike Noise (`api.arc_transport`) → `api.arc_peer` → `link_event` /
`RemoteKeyed` (`arc` node); no LinkAudio yet.

Still open after 0011:

1. **Public OpenArc CA ownership** — under MOR, separate org, or consortium?
2. **OEM commercial bands / encryption profile** — beyond Part 97/95; related #220.
3. **License of the reference library** vs the rest of MOR.
4. **Multi-path ICE**, OEM conformance beyond v0, gateway module order.
5. **Meshtastic telemetry bridge** (optional; not voice) — discovery note +
   phase-0 mapper: [arc-meshtastic-telemetry-bridge.md](arc-meshtastic-telemetry-bridge.md).
6. ~~**Vetted Noise library**~~ — accepted **A (`noiseprotocol`)** via
   `api.arc_noise`; see [arc-noise-library-options.md](arc-noise-library-options.md).

## 8. Recommendation

Pursue **Arc** as a **strategic interconnect standard**: combine AllStar’s
link model, DMR’s talkgroups and outbound NAT friendliness, EchoLink’s
presence, and APRS-like telemetry — with MOR’s radio-safety core as the
normative behavior OEMs must preserve.

Keep AllStar, EchoLink, DMR, and APRS-IS as **bridge modules** for the
installed base. Do not stall #221 modularization on this; land contracts and
an ADR first, then a LAN spike that never moves PTT ownership off-box.
