# ARC Command client protocol (handset ↔ Command Hub)

Status: **draft v0.1** — GearBox-approved amended freeze (issue [#523](https://github.com/gmisner/moreopenrepeater/issues/523),
PR [#545](https://github.com/gmisner/moreopenrepeater/pull/545); ADR [0018](../adr/0018-arc-command-handset-hub-protocol.md);
product ADR [0017](../adr/0017-arc-command-mobile-clients.md)).

Implemented as plain data in `contracts.arc_command_client` (**import that module
directly** — not re-exported from `contracts` root). **Not wired** into FastAPI,
the core, GPIO, or live RF. PWA ([#486](https://github.com/gmisner/moreopenrepeater/issues/486))
and Arc inter-repeater ([#393](https://github.com/gmisner/moreopenrepeater/issues/393))
remain separate planes.

## Scope and boundaries

| Plane | Owner | Notes |
| --- | --- | --- |
| Handset ↔ **ARC Command Hub** | This client protocol | WSS signaling; WebRTC DTLS-SRTP/Opus media; HTTPS discovery/auth |
| Hub ↔ MOR site | Site API + optional **Arc** site-to-site | Reuse [arc.md](arc.md); authenticated TLS + least-privilege machine auth (± mTLS); not handset `ARC1` |
| Site RF / PTT | **Core** only | Short **active TX lease** on site; TOT/ID authoritative on core |

Handsets are **not** Arc peers. Command Hub is a **#221 sidecar**; FastAPI is
management/config only.

## Decision record (draft v0.1)

| # | Topic | Decision |
| --- | --- | --- |
| 1 | **Media transport** | **WebRTC DTLS-SRTP/Opus** for handset media. **WSS** for versioned signaling/control. **HTTPS** for auth and discovery. **QUIC** (`quic.reserved`) **not** selected in v1 — reject at negotiation. **Opus-only** on handset wire; **PCM** for internal hub/site paths and diagnostics only. The **48 kHz Opus RTP clock** is distinct from `sample_rate_hz` processing hints. **Authenticated WSS** must bind WebRTC offer/answer/ICE/media to the operator session (invariant; runtime adapters implement in Hub/SDK). Pi WebRTC benchmarks required before production media freeze ([#529](https://github.com/gmisner/moreopenrepeater/issues/529)). |
| 2 | **Hub auth** | **OIDC/OAuth 2.0 authorization code + PKCE S256** — sole `ClientAuthMethod`. External IdPs and **self-hosted** hubs use the **same** native flow; `HubAuthPolicy.local_auth_enabled` and `oidc_issuer` describe deployment, not a second protocol. Hub-audience, scoped expiring credentials ([#525](https://github.com/gmisner/moreopenrepeater/issues/525) owns lifecycle). Optional **mTLS** hub↔site. **Do not** reuse privileged **dashboard** session/API tokens (`dashboard_token_permitted` is always false). |
| 3 | **Speaker identity** | Stable opaque namespaced `speaker_ref` (`speaker:…`) with separate callsign, display name, `source_site_id`, `source_type`, and `verification` metadata. Logs/events use `speaker_ref`; UI may show display fields. Apply [redaction.md](redaction.md) as needed. |
| 4 | **Freshness** | Defaults: **`stale_after_s` = 5**, **`offline_after_s` = 15** (≈2s site update cadence). Age the **latest valid current-site-session update** on the **Hub monotonic clock** (`site_session_age_s` / `channel_state_from_site_session_age` in sim). Explicit disconnect → **offline immediately**. **Unknown / stale / offline** cannot receive new TX grants. **Degraded** destinations may grant only when TX readiness is established independently. Stop TX lease renewals on loss of eligibility; release when reachable; core expires independently. |
| 5 | **Leases** | **Session** (`lease.granted`): **300s** wall, renewable under valid auth; heartbeat **2s**; **2** misses → revoke + fail-safe unkey; **late heartbeat does not revive** revoked/expired session. **Active TX** (core): **TTL = 1.0s** on grant and on **each valid** `tx.lease.renew` (`ACTIVE_TX_LEASE_TTL_S`); clients should send renews about every **250ms** (`tx_lease_renewal_s` / `ACTIVE_TX_LEASE_RENEWAL_S` — **cadence only**, not TTL). Bind request/renew/release to authenticated session, `grant_id`, and destination; enforce replay and freshness; **fresh hold intent** after reconnect; **no auto-TX** after reconnect; **only core grant** drives granted UI. Site **TOT** remains authoritative. Weak-network/crash/RF bench validation before production TX ([#530](https://github.com/gmisner/moreopenrepeater/issues/530)). |
| 6 | **Multi-hub** | **Explicit hub selection** (`selected_hub_id` on `client.hello`). Stable `hub_id`, **`session_affinity_id`** on welcome. **One active hub per install** in v1; **break-before-make** when switching. Same-hub reconnect may restore session affinity **without** restoring TX; before TX at a new hub, terminate or wait bounded expiry of any prior grant. **Never migrate active TX grants** between hubs. |

## Versioning

| Field | Meaning |
| --- | --- |
| `header.schema_version` | `ARC_COMMAND_SCHEMA_VERSION` (**1**) |
| `protocol.major` / `minor` | Product protocol (**0.1** draft with frozen decisions above) |

JSON Schema: [schema/arc_command_message.v1.json](schema/arc_command_message.v1.json).

## Transports

```text
  Discovery / OIDC     HTTPS  (.well-known, auth endpoints)
  Signaling/control    WSS    (versioned JSON messages in this contract)
  Real-time media      WebRTC DTLS-SRTP Opus (negotiated profile; Opus codecs only on handset)
  Hub ↔ site           Site API TLS (+ optional mTLS); Arc #393 where applicable
```

## Identity, discovery, multi-hub

1. Client loads hub discovery document over **HTTPS** (operator-configured base URL).
2. Native **OIDC + PKCE** — not dashboard tokens.
3. **WSS upgrade** carries `Authorization: Bearer` with a Hub-audience **RFC 9068**
   access JWT (verified before `client.hello`; ADR [0019](../adr/0019-arc-command-authentication-and-network-profiles.md)).
4. **`client.hello`** on **WSS** includes `selected_hub_id`, `auth_method`, transports,
   `media_offer`, `session_boot_id`, optional `session_affinity_hint` on reconnect.
5. **`hub.welcome`** confirms `hub_id`, `auth_policy`, `freshness_policy`, lease timings
   (`tx_lease_initial_s` = TTL, `tx_lease_renewal_s` = recommended renew cadence),
   `session_affinity_id`, `media_profile`, aggregated `sites[]`.

Only one hub session per client in v1; switching hubs requires ending the prior session
(no TX grant migration).

## Directory, presence, telemetry

- **`directory.snapshot`** — `ChannelRef` with `state`, `last_seen_at`, `Freshness`.
- **`presence.sites`** — `SpeakerIdentity` in `active_speaker` (metadata only).
- Hub derives `state` using `channel_state_from_last_seen` / site-session age and `ChannelFreshnessPolicy`.

The [topology companion amendment](../adr/0018-arc-command-topology-snapshot.md)
specifies `topology.snapshot` for a future, capability-negotiated revision.
The v0.1 wire continues to use the directory and presence messages above.

## Media negotiation

`media_offer` / `media.negotiate` carry `media_transport` (v1: `webrtc.rtp.srtp.opus` only).
Handset offers should list **Opus** codecs; PCM in offers is for lab/diagnostic profiles only.
Reject `quic.reserved` when negotiating v1 interop.

**Lab Hub stub (#602):** After `lease.granted`, clients may send `media.negotiate` on
authenticated WSS when `hub.welcome` advertises `webrtc.media.stub`. The Hub returns
`media.negotiate.answer` with a contract-shaped **stub** `media_profile` only — no WebRTC
peer connection, SDP, ICE, or live audio. A stub answer does **not** report media ready
and does **not** confer PTT eligibility.

## Session lease and TX

| Lease | Role |
| --- | --- |
| Session (`lease.granted`) | Operator scopes; 300s renewable; 2s heartbeat × 2 misses; no late revive |
| Active TX (`tx.decision` + `tx.lease.renew`) | 1.0s TTL reset to **accepted-receipt time + 1.0s** on grant and each accepted renew; ~250ms client **send cadence** only; core owns RF; confirmed renew acceptance in lab via in-process `ArcLabLeaseRenewalConfirming` until a future capability-negotiated `tx.lease.ack` |

### Structured TX denials (`tx.decision` `status: denied`)

All structured transmit denials arrive on **`tx.decision`** with `status: denied` and
`error.code` (there is **no** separate `tx.denied` message kind in v0.1).

| `error.code` | When | `retryable` (typical) |
| --- | --- | --- |
| `tx.busy` | Active grant already exists for the RF arbitration domain | `true` |
| `tx.replay_rejected` | `wire_nonce` reused within the replay window | `false` |
| `tx.sequence_stale` | `header.seq` did not increase within the authenticated Hub session epoch; or request ordering is inconsistent after terminal TX cleanup | `false` |
| `auth.site_scope_denied` | Operator session lacks PTT scope for site/channel | `false` |
| `tx.release_not_active` | `tx.release` did not match an active grant | `false` |

`tx.sequence_stale` is scoped to the **authenticated session epoch** (session lease +
affinity generation), not `session_boot_id` alone. Idempotency keys are scoped per Hub
session binding so identical key strings in distinct sessions do not collide.

`screen_tx_request` enforces replay, expiry, session lease, and **channel state**
(`channel_state` defaults to **unknown** — callers must pass explicit freshness).

## Hub ↔ site

| Need | Path |
| --- | --- |
| Operator roles | Hub auth — **not** dashboard token replay |
| Site credentials | Hub/server only; optional mTLS to site |
| Arc topology | Existing Arc/API contracts |
| PTT | Core arbitration; hub forwards granted intent |

## Conformance

[arc-command-client-conformance.md](../research/arc-command-client-conformance.md),
`tests/contracts/test_arc_command_client.py` (simulation only).

## Related

- [arc.md](arc.md), [arc-threat-model.md](../research/arc-threat-model.md)
- [arc-command-client-spikes.md](../research/arc-command-client-spikes.md)
- Hub sidecar scaffold: [arc-command-hub.md](../arc-command-hub.md) ([#543](https://github.com/gmisner/moreopenrepeater/issues/543))
