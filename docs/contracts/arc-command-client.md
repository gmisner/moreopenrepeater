# ARC Command client protocol (handset ↔ Command Hub)

Status: **draft v0.1** with **maintainer protocol freeze** (issue [#523](https://github.com/gmisner/moreopenrepeater/issues/523),
PR [#545](https://github.com/gmisner/moreopenrepeater/pull/545); parent epic [#521](https://github.com/gmisner/moreopenrepeater/issues/521)).
Product architecture: ADR [0017](../adr/0017-arc-command-mobile-clients.md).

Implemented as plain data in `contracts.arc_command_client`. **Not wired** into
FastAPI, the core, GPIO, or live RF. PWA ([#486](https://github.com/gmisner/moreopenrepeater/issues/486))
and Arc inter-repeater ([#393](https://github.com/gmisner/moreopenrepeater/issues/393))
remain separate planes.

## Scope and boundaries

| Plane | Owner | Notes |
| --- | --- | --- |
| Handset ↔ **ARC Command Hub** | This client protocol | WSS signaling; WebRTC RTP/SRTP Opus media; HTTPS discovery/auth |
| Hub ↔ MOR site | Site API + optional **Arc** site-to-site | Reuse [arc.md](arc.md); optional **mTLS** hub↔site; not handset `ARC1` |
| Site RF / PTT | **Core** only | Short **active TX lease** on site; TOT/ID authoritative on core |

Handsets are **not** Arc peers. Command Hub is a **#221 sidecar**; FastAPI is
management/config only.

## Decision record (frozen for draft v0.x)

| # | Topic | Decision |
| --- | --- | --- |
| 1 | **Media transport** | **WebRTC RTP/SRTP** with **Opus** for real-time media. **WSS** for versioned signaling/control. **HTTPS** for auth and discovery. **QUIC** (`quic.reserved`) not selected in v1 — future evaluation only. Validate WebRTC resource use on Pi before production media freeze ([#529](https://github.com/gmisner/moreopenrepeater/issues/529)). |
| 2 | **Hub auth** | **OIDC/OAuth 2.0 authorization code + PKCE** for native clients. Support external IdPs **and** lightweight self-hosted local auth. Scoped credentials, secure storage, expiration, revocation. Optional **mTLS** hub↔site. **Do not** reuse privileged **dashboard** session/API tokens on the client protocol (`HubAuthPolicy.dashboard_token_permitted` is always false). |
| 3 | **Speaker identity** | Stable opaque namespaced `speaker_ref` (`speaker:…`) with separate callsign, display name, `source_site_id`, `source_type`, and `verification` metadata. Logs/events use `speaker_ref`; UI may show display fields. Apply [redaction.md](redaction.md) for callsign/coarse location as needed. |
| 4 | **Freshness** | Configurable defaults: **`stale_after_s` = 5**, **`offline_after_s` = 15** (≈2s site update cadence). Explicit disconnect → **offline immediately**. **Stale/offline** destinations **cannot** receive new TX grants (`tx.destination_stale` / `tx.destination_offline`). |
| 5 | **Leases** | **Operator session lease:** **300s** wall, **renewable**, heartbeat **2s**, **2** misses → revoke + fail-safe unkey. **Active TX lease** (core-enforced): initial **1s**, renew every **250ms** via `tx.lease.renew`. Site **TOT** remains authoritative. Weak-network/crash/RF bench validation required before production TX. **No automatic TX after reconnect.** |
| 6 | **Multi-hub** | **Explicit hub selection** (`selected_hub_id` on `client.hello`). Stable `hub_id`, **`session_affinity_id`** on welcome for reconnect. **One active hub session per client in v1.** Design for future federation/failover; **never migrate active TX grants** between hubs. |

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
  Real-time media      WebRTC RTP/SRTP Opus (negotiated profile)
  Hub ↔ site           Site API TLS (+ optional mTLS); Arc #393 where applicable
```

## Identity, discovery, multi-hub

1. Client loads hub discovery document over **HTTPS** (operator-configured base URL).
2. Native auth via **PKCE** or **local self-hosted** auth — not dashboard tokens.
3. **`client.hello`** on **WSS** includes `selected_hub_id`, `auth_method`, transports,
   `media_offer`, `session_boot_id`, optional `session_affinity_hint` on reconnect.
4. **`hub.welcome`** confirms `hub_id`, `auth_policy`, `freshness_policy`, lease timings,
   `session_affinity_id`, `media_profile`, aggregated `sites[]`.

Only one hub session per client in v1; switching hubs requires ending the prior session
(no TX grant migration).

## Directory, presence, telemetry

- **`directory.snapshot`** — `ChannelRef` with `state`, `last_seen_at`, `Freshness`.
- **`presence.sites`** — `SpeakerIdentity` in `active_speaker` (metadata only).
- Hub derives `state` using `channel_state_from_last_seen` and `ChannelFreshnessPolicy`.

## Media negotiation

`media_offer` / `media.negotiate` carry `media_transport` (v1: `webrtc.rtp.srtp.opus`).
Opus codec choice as today; PCM remains for internal hub/site paths and diagnostics.

## Session lease and TX

| Lease | Role |
| --- | --- |
| Session (`lease.granted`) | Operator scopes; 300s renewable; 2s heartbeat × 2 misses |
| Active TX (`tx.decision` + `tx.lease.renew`) | 1s initial; 250ms renewal while keyed; core owns RF |

`screen_tx_request` enforces replay, expiry, session lease, and **channel state**
before grant.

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