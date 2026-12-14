# ARC Command client protocol (handset ↔ Command Hub)

Status: **draft** (issue [#523](https://github.com/gmisner/moreopenrepeater/issues/523),
parent epic [#521](https://github.com/gmisner/moreopenrepeater/issues/521)).
Product architecture: **accepted** ADR
[0017](../adr/0017-arc-command-mobile-clients.md) ([#522](https://github.com/gmisner/moreopenrepeater/issues/522),
PR [#542](https://github.com/gmisner/moreopenrepeater/pull/542)).

Implemented as plain data in `contracts.arc_command_client`. **Not wired** into
FastAPI, the core, GPIO, or live RF. The PWA ([#486](https://github.com/gmisner/moreopenrepeater/issues/486))
and autonomous repeating are unchanged.

## Scope and boundaries

| Plane | Owner | Notes |
| --- | --- | --- |
| Handset ↔ **ARC Command Hub** | Versioned **client protocol** (this doc) | TLS expected; Opus primary on media wire per ADR 0017 |
| Hub ↔ MOR site | Existing dashboard/API patterns; **Arc site-to-site** where hub aggregates Arc topology | Reuse [arc.md](arc.md) — do not redefine `ARC1` / CBOR signaling casually |
| Site RF / PTT | **Core** only | Handsets send **requests**; grant/deny/release + leases; no GPIO from iOS |

Handsets are **not** Arc `site_id` peers in v1. Operator identity and leases live
on the client protocol; repeater Arc keys stay on sites.

Real-time media and PTT arbitration run in a **modular Command Hub sidecar**
([#221](https://github.com/gmisner/moreopenrepeater/issues/221)). FastAPI may
configure and report status; it must not own the real-time client media loop.

Recording and transcription are **out of MVP** (metadata only per ADR 0017).

## Versioning

| Field | Meaning |
| --- | --- |
| `header.schema_version` | Integer on every message (`ARC_COMMAND_SCHEMA_VERSION`, currently **1**) |
| `protocol.major` / `protocol.minor` on hello/welcome | Negotiated product protocol (`CLIENT_PROTOCOL_MAJOR.MINOR`, draft **0.1**) |

Major mismatch → reject session. Client minor newer than hub → reject. Optional
fields may be added on minor bumps; renames or semantic changes require a new
major.

JSON Schema (generated): [schema/arc_command_message.v1.json](schema/arc_command_message.v1.json).

## Identity and discovery

1. **Transport connect** — operator-run Hub endpoint (LAN / VPN / TestFlight-backed
   staging). Production assumes TLS; lab fixtures may use plain WebSocket/TCP in
   spikes only.
2. **`client.hello`** — `client_install_id`, `device_model`, `protocol`,
   `media_offer`, optional `operator_ref` (hub profile handle, **not** an Arc static
   key), `session_boot_id`.
3. **`hub.welcome`** — `hub_id`, matching `protocol`, chosen `media_profile`,
   `heartbeat_interval_s`, aggregated `sites[]`, hub `capabilities[]`.

Multi-hub federation is **future**; messages carry a single `hub_id` today.
Hubs may be self-hosted on the same LAN as sites or on a dispatcher VPN with no
mandatory public cloud.

## Presence and directory

- **`directory.subscribe`** — channel id filter (empty = all authorized).
- **`directory.snapshot`** — `ChannelRef` rows: site, label, talkgroup id,
  service class, `ptt_allowed`, `state` (`online` \| `degraded` \| `offline` \|
  `stale`), optional `Freshness`.
- **`presence.client`** — foreground flag + monitored channel ids (scan/mix hints).
- **`presence.sites`** — hub-aggregated rows with `last_seen_at`, `Freshness`,
  optional `active_speaker_ref` (metadata only — no audio content).

Stale/offline: consumers treat `Freshness.is_stale(now)` and `state=stale` as
untrusted for PTT destination selection. Hub marks sites offline when site API
or Arc presence exceeds configured thresholds (exact thresholds — open question
for protocol owner).

## Telemetry freshness

Directory and presence carry `Freshness` (`observed_at`, `max_age_s`) from
Stage 2 [README.md](README.md). Activity and RF metadata on the hub plane are
**not** a replacement for site `contracts.arc` `telemetry.report`; hub may
forward/redact summaries per site policy.

## Media negotiation

- Handset **`media_offer`**: ordered `ClientCodec` list (`opus_nb`, `opus_wb`,
  `lpcm16_8k`, `lpcm16_16k`); default frame 20 ms.
- Hub **`media_profile`** in welcome and **`media.negotiate`** / **`media.negotiate.answer`**:
  single chosen codec + `sample_rate_hz`.
- **Opus primary** on the handset wire; **PCM** for internal hub/site processing,
  diagnostics, and optional compatibility paths.
- Normative codec freeze requires latency/quality/Pi benchmarks ([#529](https://github.com/gmisner/moreopenrepeater/issues/529));
  negotiation fields are present in drafts before benchmarks complete.

Binary media framing on the client plane is **not** frozen in this issue — control
messages in this contract set; media bytes follow the negotiated profile in a
separate draft (WebRTC data channel vs QUIC vs WebSocket binary TBD — see open
questions on #523).

## Session lease, heartbeat, auth

After welcome, hub issues **`lease.granted`**: `lease_token`, `expires_at`,
`scopes` (`monitor`, `ptt.request`, `directory.read`), `heartbeat_interval_s`.

- **`session.heartbeat`** — must arrive within `heartbeat_interval_s`; **two**
  consecutive misses revoke the lease (fail-safe unkey at site — ADR 0017 / #221).
- **`lease.denied`** — `StructuredError` (auth failure, policy, unknown operator).

Disconnect, hub crash, or lease expiry → **no auto-TX after reconnect**; client
must obtain a new lease and a **new** TX grant. Pattern reference: proposed
[ADR 0007](../adr/0007-shared-radio-lease.md) (core-mediated leases — instructive,
not normative for Command until approved separately).

Replay: each **`tx.request`** and **`tx.release`** carries `wire_nonce`; hub
rejects duplicates via `ReplayGuard` (`tx.replay_rejected`).

## TX request / grant / deny / release

| Message | Role |
| --- | --- |
| `tx.request` | Idempotent PTT intent: `lease_token`, `channel_id`, `idempotency_key`, `deadline`, `wire_nonce` |
| `tx.decision` | `granted` (+ `grant_id`), `denied`, `duplicate`, `expired`, `revoked` |
| `tx.release` | End hold-to-talk; references `grant_id` + fresh `wire_nonce` |

Hub applies `screen_tx_request` (expiry, idempotency ledger, lease scope, replay)
before forwarding intent to the site path. Site **core** still arbitrates RF
(same invariant as `SpeakRequest` / Arc `RemoteKeyed`).

GMRS: channels with `service_class=gmrs` or `ptt_allowed=false` must not receive
grants (align with `voice_link_allowed` on Arc — hub enforces before site).

## Hub ↔ site (reuse Arc / API)

| Need | Reuse |
| --- | --- |
| Site list, roles, tokens | Existing dashboard hub / per-site API auth |
| Arc link topology / health | `GET /api/arc`, Arc presence/telemetry contracts where applicable |
| RF keying | Core only — hub adapter requests through scoped site channel, not handset `ARC1` |

Do not embed Arc Noise static keys on handsets. Hub holds site credentials; handsets
hold operator leases only.

## Conformance harness (simulation)

Case IDs in [arc-command-client-conformance.md](../research/arc-command-client-conformance.md)
and `tests/contracts/test_arc_command_client.py`. Golden JSON under
`tests/contracts/fixtures/arc_command_*.json`.

## Related

- [arc.md](arc.md) — site-to-site Arc
- [arc-threat-model.md](../research/arc-threat-model.md)
- [arc-command-client-spikes.md](../research/arc-command-client-spikes.md) — Apple PTT, multi-channel cost, Opus-on-Pi plan
- Research inventory: [arc-command-mobile-inventory.md](../research/arc-command-mobile-inventory.md) (when ADR 0017 lands on `main`)