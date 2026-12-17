# ADR 0018: ARC Command handset–Hub protocol and transmit leases

Status: **accepted (draft v0.1, production gates pending)** — 2026-12-14.
GearBox approved amended draft v0.1 on issue [#523](https://github.com/gmisner/moreopenrepeater/issues/523)
(Software Architect advisory, December 2026). Parent product ADR
[0017](0017-arc-command-mobile-clients.md). Wire shapes:
[arc-command-client.md](../contracts/arc-command-client.md),
`contracts.arc_command_client`, [arc_command_message.v1.json](../contracts/schema/arc_command_message.v1.json).

Relates to [#521](https://github.com/gmisner/moreopenrepeater/issues/521),
[#523](https://github.com/gmisner/moreopenrepeater/issues/523),
PR [#545](https://github.com/gmisner/moreopenrepeater/pull/545).

**Scope:** Normative handset↔**ARC Command Hub** protocol decisions not duplicated
in ADR 0017. **No live RF, GPIO, or core PTT implementation** in the contract PR;
benchmark and hardware gates remain separate per #221 / AGENTS.md.

## Context

ADR 0017 locked product shape (native SwiftUI, self-hostable Hub, Opus-primary
media, sidecar adapter, no handset Arc peer). Six protocol parameters were frozen
on #523 and reviewed by Software Architect. GearBox accepted the **amended**
freeze: dual leases with corrected TX TTL semantics, single OIDC+PKCE auth method,
freshness defaults, multi-hub rules, and WebRTC/WSS/HTTPS plane split.

This ADR records those decisions for implementers of [#524](https://github.com/gmisner/moreopenrepeater/issues/524)
(SDK), [#543](https://github.com/gmisner/moreopenrepeater/issues/543) (Hub sidecar),
and [#525](https://github.com/gmisner/moreopenrepeater/issues/525) (auth lifecycle).

## Decision record (draft v0.1)

| # | Topic | Decision |
| --- | --- | --- |
| 1 | **Control / discovery / media planes** | **HTTPS** discovery and OIDC; **WSS** versioned JSON signaling; **WebRTC DTLS-SRTP/Opus** for handset real-time media. **QUIC deferred** — reject `quic.reserved` at negotiation. **Opus-only** on handset transport; **PCM** internal/diagnostic only. Distinguish **48 kHz Opus RTP clock** from processing/sample-rate hints. **Authenticated WSS** must bind WebRTC offer/answer/ICE/media to the operator session (contract invariant; adapters implement later). |
| 2 | **Handset auth** | **OIDC OAuth 2.0 authorization code + PKCE S256** — the sole `ClientAuthMethod`. Self-hosted IdP is **another deployment of the same flow**, not a second credential protocol (`HubAuthPolicy.local_auth_enabled` + `oidc_issuer` note deployment). Hub-audience, scoped expiring credentials; **no dashboard token reuse**. Hub↔site: authenticated TLS + least-privilege machine auth (± mTLS). Credential lifecycle: #525. |
| 3 | **Speaker identity** | Opaque Hub-namespaced `speaker_ref`; callsign/display/source/verification are display metadata, not PTT authority. Redact credentials, audio, SDP/ICE, and personal display from routine telemetry. |
| 4 | **Freshness** | **stale ≥ 5s**, **offline ≥ 15s** from latest valid current-site-session update on **Hub monotonic clock**; explicit disconnect → **offline immediately**. **Unknown / stale / offline** deny new TX grants; **degraded** only if TX readiness is established independently. Simulator helpers must not default to implicit ONLINE for TX screening. |
| 5 | **Dual leases** | **Session:** 300s renewable under valid auth; heartbeat **2s**; revoke after **2** misses; **late heartbeat does not revive** revoked/expired session. **Active TX (core):** **TTL = 1.0s** on issue **and** on each valid `tx.lease.renew` receipt; **250ms** is **sender cadence only** (`tx_lease_renewal_s`), not renewed TTL. Bind request/renew/release to authenticated session, grant, and destination; enforce ordering/freshness/replay; fresh hold intent after reconnect; stop renewals on loss of TX eligibility; **only core grant** drives granted UI; core unkey independent of control/media/logging. Site TOT remains authoritative. |
| 6 | **Multi-hub** | **One active selected Hub** per install; break-before-make; stable Hub ID + session affinity on reconnect **without restoring TX**; before TX at a new Hub, confirm prior grant terminated or wait bounded expiry; **no cross-Hub grant migration**. |
| 7 | **Packaging** | Import ARC Command as `contracts.arc_command_client` only — **no eager export** from `contracts` package root (core/API must not pull handset protocol via shared `__init__`). |

## Invariants (radio safety, inherited)

- Core owns RF/PTT/TOT/ID; hub forwards intent; fail-safe unkey on disconnect/revoke.
- No automatic TX after reconnect; no GPIO proof of RF.
- Optional modules and Hub must not block real-time core paths (#221).

## Production gates (not satisfied by draft contracts)

| Gate | Issues / work |
| --- | --- |
| Pi WebRTC CPU/RAM/latency | #529, #532 |
| Auth hardening, token storage, revoke on open sessions | #525 |
| iOS fail-safe unkey, crash/suspend, grant UX | #530, #533 |
| Weak-network TX lease + RF bench timing | #523 follow-on, maintainer sign-off |
| Live RF / production media profile | Separate PRs + GearBox approval |

Until gates clear, parameters remain **draft v0.1** for lab/mock SDK and isolated
Hub scaffolding only.

## Consequences

- PR #545 (contracts/tests/sim) may merge after CI green and PM checklist; does
  not wire Hub, SDK, or live RF.
- ADR 0017 remains the product ADR; implementers read **0017 + 0018 + contracts**.
- Downstream #524/#543 use this ADR and `arc-command-client.md` as architecture
  reference; QUIC and PCM-on-handset are out of scope for v1 wire.

## Related

- [0019-arc-command-authentication-and-network-profiles.md](0019-arc-command-authentication-and-network-profiles.md) — OIDC lifecycle, profiles, Hub JWT admission (#525)
- [Proposed Watch session ownership and transmit](0020-arc-command-watch-session-ownership-and-transmit.md) ([#576](https://github.com/gmisner/moreopenrepeater/issues/576))
- [Topology companion amendment](0018-arc-command-topology-snapshot.md) — optional handset topology in the next protocol revision (#536)
- [0007-shared-radio-lease.md](0007-shared-radio-lease.md) — heartbeat/revoke pattern reference
- [arc-threat-model.md](../research/arc-threat-model.md)
- [arc-command-client-conformance.md](../research/arc-command-client-conformance.md)
