# ADR 0011: Arc operations, placement, and addressing

Status: **accepted** (2026-12-03, issue #393, extends accepted ADR 0010).
Operational defaults locked. Production Arc module remains optional and
**disabled by default**; no RF/PTT ownership moves off the core.

Spikes already on `main` prove framing, Noise XX (spike helper), AEAD media,
CBOR signaling, optional Opus, and an outbound `ARCR` relay. This ADR locks
the **operational** defaults that bite first implementations.

## Context

ADR 0010 fixed protocol identity (Arc / OpenArc), planes, codecs, auth shape,
NAT profiles, and radio-safety invariants. Open questions remained around
where Arc sits in MOR, how many sites mix audio, IDs, versioning, audio
policy, DTMF, schedules, directory privacy, and abuse controls.

## Decisions

### Placement and core boundary

1. **Arc runs as an optional API-side link module** (same class as today's
   AllStar link service): it speaks Noise/media/relay on the network and
   feeds the core only via existing `link_event` / `link_sync` /
   `RemoteKeyed`-style contracts. It does **not** live inside the real-time
   audio callback, and it never calls GPIO/PTT itself.
2. **TX arbitration stays in the core.** Precedence for v1 (highest first):
   local RF user → existing safety (TOT / disable / GMRS refuse) →
   explicit operator priority links → Arc talkgroup/peer → other optional
   bridges (AllStar / DMR) as already mixed today. Exact numeric weights can
   be tuned in config later without a wire break.
3. **Arc-originated traffic uses the local site's hang time, courtesy tone,
   and ID rules.** The receiving core treats Arc audio like other link audio:
   local ID still goes out on the local transmitter on the local schedule;
   remote sites are responsible for their own ID. No “network ID” that keys
   RF without the core.

### Addressing

4. **Binary `site_id` and `talkgroup_id` stay `u32` on `ARC1`.** Ids are
   **issued** (operator, club CA, or later OpenArc registry), not chosen as
   raw random 32-bit values. Signaling may still carry string `from_site` /
   `to_site` labels. A future `ARC2` may add u64 if decentralized random
   minting becomes a goal; do not half-migrate on the wire.
5. **Talkgroups are flat u32** with optional string names in the directory /
   dashboard only. Who may create a TG is an ACL on the CA/club policy, not
   a wire opcode in v1.
6. **Callsign validation is not required** for peer crypto or private meshes.
   Callsign remains metadata for display/ID. Optional license checks are a
   later public-directory policy, not v1.

### Identity lifecycle (without boiling a public CA)

7. **v1 trust:** pinned peer pubkeys / TOFU with operator confirmation, plus
   an optional **club/OEM intermediate** later. No requirement to run a public
   OpenArc CA before the module ships.
8. **Let's Encrypt** may protect hosted HTTPS (directory, relay admin), not
   Arc site identity.
9. **Revocation v1:** signed deny-list (site_id / pubkey hash) fetched on a
   timer and on session setup. OCSP-style checks are deferred.
10. **Site private keys never appear** in support bundles, logs, or plain
    backups. Dashboard export of identity material is opt-in, encrypted, and
    audited — or not offered in v1 (prefer regenerate + re-pin).

### Versioning and path health

11. **Version negotiation:** `session.hello` advertises `arc_version` (wire
    major, e.g. 1) and capability flags. If majors differ, `session.reject`
    with `version.unsupported`. Minors are additive.
12. **Ordering / clocks:** media and safety use `session_id` + `seq` (and
    `boot_id` on signaling). Wall-clock is telemetry/UI only. Chrony remains
    best-effort; clock jumps must not stick PTT.
13. **Partial outage:** expose link state `up` | `degraded` | `down`.
    Degraded = session up but loss/jitter over thresholds (config). UI shows
    degraded; audio may continue; operator can force disconnect. Hard fail
    (auth, deny-list, GMRS, timeout) → `down` and unkey grant.
14. **IPv6:** dual-stack preferred; IPv6-only sites must work on `direct` /
    `outbound` the same as IPv4. No IPv4-only assumption in the module API.

### Topology and mixing

15. **v1 topology:** pairwise links and talkgroups. For a TG with N sites,
    each site sends media to the TG's distribution path (relay fanout or
    mesh of sessions). **Mixing for the local transmitter is local** (core
    `LinkAudio`): one combined Arc RX bus into the core, not a remote
    “cloud mixer” that owns PTT.
16. **3+ sites on one TG:** v1 uses **relay fanout** of the same encrypted
    media (or multiple pairwise sessions). No SFU that decrypts audio. A
    decrypting conference mixer is explicitly out of scope for v1 (would
    break “relay is ciphertext-only”).
17. **Permanent and scheduled links** use the existing MOR link-schedule /
    favorites machinery; Arc is another link target type. Schedules never
    bypass GMRS refuse or deny-list.

### Audio and DTMF

18. **Levels:** apply a soft limiter on Arc RX before the core mixer (config
    gain + ceiling). No mandatory AGC in v1; optional later.
19. **Duplex:** Arc backhaul is full-duplex capable; **RF remains half-duplex
    as today**. Doubling / lockout behavior stays the core's. Arc must not
    invent a second lockout state machine.
20. **DTMF / macros over Arc:** default **block** remote DTMF from keying
    local macros. Optional “accept DTMF from linked sites” is off by default
    and audited when enabled. Local macros that change Arc links send Arc
    control methods; they do not inject DTMF into the Opus stream as the
    control plane.

### Directory, relay, abuse, observability

21. **Directory privacy (v1):** default private — peers and endpoints are
    not published globally. A public directory is opt-in and should prefer
    relay hints over raw IP publication.
22. **Hosted relay:** optional; self-hosted relay remains first-class. Relay
    sees `ARCR` routing metadata, not media plaintext.
23. **Rate limits:** bound session handshakes, control methods, and media
    packet rates per peer; on violation, drop and eventually disconnect.
    Never answer abuse by keying RF.
24. **Observability:** emit structured versioned events (`arc.session.*`,
    `arc.link.*`, `arc.degraded`, `arc.deny`) with correlation ids; redact
    secrets; **omit audio and DTMF content** by default (same as #221).
25. **Sysop responsibility:** docs state clearly that the local control
    operator remains responsible for what the transmitter puts on RF,
    including Arc-originated audio.

### Operator UI (research mockups only)

25a. **Dashboard direction (non-normative HTML):** mesh peer list and geo
    node map live under `docs/research/` —
    [arc-mesh-dashboard-mockup.html](../research/arc-mesh-dashboard-mockup.html)
    and [arc-node-map-mockup.html](../research/arc-node-map-mockup.html).
    Positions come from telemetry (or fixed coords); sites without a fix are
    listed, not plotted. Not wired to production Mantine pages yet.

### Module staging

26. **First implementation slice after acceptance:** scaffold the API-side
    Arc module (config facet, disabled by default, loopback spike behind
    `arc_spike_loopback`), still no default-on production RF path and no
    `link_event` peer sessions yet. Gateways (Arc↔AllStar/DMR) stay later
    modules.

## Non-goals (still)

- Public OpenArc CA as a launch blocker
- Callsign license proof as a launch blocker
- Decrypting multiparty SFU / cloud mixer
- RF encryption on Part 97/95
- Replacing AllStar/EchoLink/DMR reach in v1

## Decision checklist

- [x] API-side module + core via `link_event` / `RemoteKeyed` only
- [x] u32 issued ids; TG flat u32; no callsign proof in v1
- [x] Pinned/TOFU (+ optional club CA later); LE for HTTPS only
- [x] Version reject on major mismatch; seq-based safety; degraded state
- [x] Local mix; relay fanout for N>2; no decrypting SFU in v1
- [x] Local hang/ID rules; limiter; DTMF-from-link off by default
- [x] Private directory default; rate limits; structured Arc events

## Considered options

- **Arc inside the core process on the audio thread.** Rejected: network and
  crypto must not block real-time audio; contradicts AGENTS.md invariants.
- **Random u32 site ids without a registry.** Rejected for v1 collision risk;
  prefer issued u32 or wait for ARC2 u64.
- **Decrypting conference server.** Rejected for v1: breaks ciphertext-only
  relay and expands trust.
- **DTMF always passed through.** Rejected: linked-site macro injection is a
  foot-gun; opt-in only.

## Consequences

- Implementation can scaffold against these defaults without re-litigating
  ADR 0010.
- Wire `ARC1` media headers keep u32 ids; changing width needs `ARC2`.
- A public mesh / OpenArc CA remains a product phase after private linking
  works.
