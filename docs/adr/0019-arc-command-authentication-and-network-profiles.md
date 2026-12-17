# ADR 0019: ARC Command authentication and network profiles

Status: **accepted (lab-only vertical slice; production evidence pending)** — 2026-12-14.
GearBox approved amended Option A on issue [#525](https://github.com/gmisner/moreopenrepeater/issues/525)
(Software Architect advisory, December 2026). Parent epic
[#521](https://github.com/gmisner/moreopenrepeater/issues/521). Product ADR
[0017](0017-arc-command-mobile-clients.md); handset protocol ADR
[0018](0018-arc-command-handset-hub-protocol.md) (auth **method** frozen there;
this ADR owns **lifecycle**, storage, profiles, and Hub admission).

Wire shapes: [arc-command-client.md](../contracts/arc-command-client.md),
`contracts.arc_command_client`.

## Context

ADR 0018 locks **OIDC authorization-code + PKCE S256** as the sole
`ClientAuthMethod`. Handsets must authenticate to a self-hostable **ARC Command
Hub**, store refresh material safely, support multiple **network profiles**,
switch hubs with session release, and logout with sensitive-state wipe — without
reusing MOR dashboard tokens and without RF/PTT authority on the client.

Issue #525 records GearBox gates: RFC 9068 JWT admission, least-privilege scopes,
Bearer on lab WSS upgrade before `client.hello`, and a documented external IdP
reference (no embedded IdP in the repo).

## Decision record (lab MVP)

| # | Topic | Decision |
| --- | --- | --- |
| 1 | **Client OIDC UX** | **ASWebAuthenticationSession** + public-client authorization code + **PKCE S256** (iOS 18+). Issuer-validated OIDC discovery; CSPRNG for verifier/state/nonce; one-use values **tied to the initiating profile**; exact registered callback; issuer mix-up defense (prefer RFC 9207). Prefer app-associated HTTPS callback; a single app-owned reverse-DNS scheme only for documented private/offline lab paths. **No** profile-supplied arbitrary redirects, embedded `WKWebView`, or client secrets. |
| 2 | **Credential storage** | App-private Keychain, **non-synchronizing**, `kSecAttrAccessibleWhenUnlockedThisDeviceOnly` for **refresh tokens only**. Access token, ID token (when needed for validation), lease credentials, and pending transaction secrets stay **memory-only**. App Groups and locked-device refresh are **out of MVP**. |
| 3 | **Hub admission** | One MVP verifier: **RFC 9068** signed JWT access token (`typ: at+jwt`). Authenticate **before** `client.hello` via `Authorization: Bearer` on the lab WSS upgrade (in-process signaling uses the same admission API). Verify configured issuer, key, signature, algorithm, access-token type, exact Hub **audience**, expiry, and current Hub operator/site/channel permissions (principal = issuer + subject). **Reject** ID tokens, refresh tokens, and dashboard tokens for admission. Recommend **≤5 min** lab access lifetime; Hub session lease wall is capped by `min(token exp, ADR 0018 300s lease)`. **Defer** opaque tokens and introspection. |
| 4 | **Network profiles** | Versioned, nonsensitive records: local id/name, HTTPS Hub base URL, expected Hub ID, exact issuer URL, resource audience, public client ID when per-deployment, optional LAN/VPN label. Redirect URI is **app-controlled**; credentials are **outside** profile records/exports. System TLS; validate discovery and signaling origin before sending credentials; trust-tuple change forces re-enrollment. |
| 5 | **Switch / logout** | Stop TX intent → cancel/fence pending ops → best-effort release → disconnect → wipe outgoing Hub/session state and profile credentials; **keep** profile config; require fresh auth on revisit. Local logout does **not** wait on IdP revoke. Before TX at a new Hub, confirm prior grant terminated or wait bounded safe expiry. Same-profile Wi‑Fi/VPN path change uses reconnect rules only (no TX restore / no Hub switch). Serialize refresh rotation on the client; late refresh must not re-auth a logged-out or switched profile. |
| 6 | **IdP** | **Separately operated OIDC IdP only** in v1 — document a self-hosted reference on LAN/private VPN. **No** embedded IdP, MOR cloud dependency, password endpoint, or vendor-specific discovery path in this repository. Lab tests may use signed JWT fixtures + JWKS; production wires a real IdP to the same verifier interface. |
| 7 | **Hub ↔ site** | **Defer mTLS**. Mock sites only in the #525 slice. No dashboard credentials; never forward handset tokens to sites. |
| 8 | **Revocation** | On logout, Hub-admin revoke, or verified IdP revoke / permission loss: invalidate Hub auth, stop renewals, release if reachable, clear leases, close WSS independently of traffic. Lab exercises the revocation interface; production still needs measured max enforcement delay and a fail-closed stale-revocation policy (follow-on). |

## Scope mapping (lab)

JWT custom claim namespace `mor_arc` (documented in Hub lab reference):

| Claim | Meaning |
| --- | --- |
| `mor_arc.scopes` | Subset of Hub `LeaseScope` values (`monitor`, `directory.read`, `ptt.request`) |
| `mor_arc.sites` | Optional site IDs allowed for **PTT** (least privilege; omit = no site TX) |
| `mor_arc.channels` | Optional channel IDs for finer PTT bind (future) |

Hub grants session lease scopes **only** from verified JWT claims — never all scopes by default.

## Invariants (inherited)

- Core owns RF/PTT/TOT/ID; Hub forwards intent; fail-safe unkey on disconnect/revoke.
- No dashboard token reuse; redact credentials from telemetry ([redaction.md](../contracts/redaction.md)).
- No automatic TX after reconnect; one active Hub per install (#521 / ADR 0018).
- Core and PWA auth paths unchanged by this ADR.

## Lab deliverables (#525)

| Component | Lab scope |
| --- | --- |
| `docs/adr/0019-…` (this ADR) | Accepted lab scope + production gates |
| `apps/ArcCommand/ClientSDK` | Profile store, Keychain refresh store, OIDC + PKCE, ASWebAuthenticationSession seam, in-memory access token, logout/switch hooks |
| `src/arc_command_hub` | JWT verifier, Bearer admission gate, scope mapping, revoke/session teardown hooks |
| Tests | Negative admission, site-scope denial, two-session isolation, redaction, expiry/revoke, refresh/switch/logout races (sim) |

**Forbidden in the lab slice:** stub fallback on real ingress; production WSS deployment; live RF/GPIO/core PTT; PWA auth changes; core importing auth stacks; embedded IdP; App Groups; mTLS implementation; opaque + introspection path.

## Production gates (not satisfied by lab slice)

| Gate | Work |
| --- | --- |
| Physical iOS 18 sign-in + Keychain smoke | TestFlight / device lab notes |
| TestFlight LAN/VPN + private CA callbacks | #525 follow-on spikes |
| Measured revocation enforcement delay | Hub + IdP integration |
| Sender-constrained tokens for TX-capable scopes | Security review |
| Fail-safe unkey on device | #530, #533 |

Until gates clear, treat Hub/SDK auth wiring as **lab/mock only** per ADR 0018 draft v0.1.

## Consequences

- ADR 0018 remains the protocol ADR; implementers read **0017 + 0018 + 0019 + contracts**.
- [arc-command-client.md](../contracts/arc-command-client.md) notes Bearer on WSS and profile fields minimally; lifecycle detail lives here.
- Rollback: disable Hub admission requirement in lab configs only; stop Hub process; remove app profiles — core and PWA unaffected.

## Related

- [#525](https://github.com/gmisner/moreopenrepeater/issues/525) — implementation story
- [Proposed Watch session ownership and transmit](0020-arc-command-watch-session-ownership-and-transmit.md) ([#576](https://github.com/gmisner/moreopenrepeater/issues/576))
- [arc-command-hub.md](../arc-command-hub.md) — lab Hub scaffold + auth reference
- [arc-threat-model.md](../research/arc-threat-model.md)
