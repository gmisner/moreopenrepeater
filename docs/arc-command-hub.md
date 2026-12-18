# ARC Command Hub sidecar (scaffold #543 + lab signaling #591)

Status: **lab** — parent epic [#521](https://github.com/gmisner/moreopenrepeater/issues/521),
scaffold [#543](https://github.com/gmisner/moreopenrepeater/issues/543)/[#546](https://github.com/gmisner/moreopenrepeater/pull/546),
signaling adapter [#591](https://github.com/gmisner/moreopenrepeater/issues/591). Product ADR
[0017](adr/0017-arc-command-mobile-clients.md); protocol ADR
[0018](adr/0018-arc-command-handset-hub-protocol.md); auth ADR
[0019](adr/0019-arc-command-authentication-and-network-profiles.md); wire shapes in
[arc-command-client.md](contracts/arc-command-client.md) and
`contracts.arc_command_client` (**import that module only**).

## Role

The Hub is a **#221 modular sidecar**: it terminates the versioned handset
protocol, aggregates multiple MOR sites, and forwards **PTT intent** toward site
cores. It does **not** own RF, GPIO, or TOT/ID. If the Hub stops, each site
must keep autonomous repeating.

| Plane | Transport | This lab build |
| --- | --- | --- |
| Discovery / OIDC | HTTPS | Documented; `#525` owns credential lifecycle; no IdP wiring here |
| Signaling | **WSS** JSON (**ARC Command protocol v0.1**) | `LabSignalingServer` → per-connection `CommandHub.terminate()`; Bearer at upgrade (ADR 0019) |
| Handset media | WebRTC DTLS-SRTP Opus | Stub capability only; Pi benchmarks `#529` before production |
| Hub ↔ site | Site API TLS (± mTLS) | Mock site-session ages only; no live site sockets |
| Management | HTTP `/health`, `/metrics`, `/manifest` | Stdlib `ModuleHttpServer` — **not** FastAPI |

### Lab signaling (#591)

```text
handset lab client
  → WSS (networked lab, cert verification)
     or opt-in clear WS on loopback only (automated tests + synthetic JWTs)
  → Bearer admission before upgrade (LabJWTVerifier + configured JWKS)
  → ARC Command v0.1 JSON frames
  → connection-scoped CommandHub.terminate()
  ← welcome / session.lease / tx.decision / …
```

- **WSS** is the networked lab default (`MOREOPENREPEATER_ARC_COMMAND_HUB_SIGNALING=1` plus TLS cert/key env vars).
- **Clear WS** requires `MOREOPENREPEATER_ARC_COMMAND_HUB_SIGNALING_CLEAR_WS=1` and a loopback bind host.
- Each socket owns its own `CommandHub` (leases/principal). Close clears that connection; reconnect needs fresh admission + hello (no restored TX).
- **Idle auth teardown (ADR 0019 §8):** revocation and token expiry close the affected socket and clear admission/session/TX leases without waiting for a follow-up frame. Unrelated principals stay connected.
- Malformed / unsupported frames get a stable WebSocket close (`1003`); replies and logs must not echo client secrets.
- Media and live site/core integration stay under separate gates.

### Bind, JWKS, and client trust (separate-process lab)

The process listener does **not** use the import-time ephemeral key from
`lab_tokens`. Configure issuer, audience, and **public** JWKS explicitly; keep
the signing PEM with the lab issuer / test harness only.

| Concern | Guidance |
| --- | --- |
| Bind | Networked lab: WSS + cert/key. Clear WS: loopback + `SIGNALING_CLEAR_WS=1` only. |
| Issuer / audience | `MOREOPENREPEATER_ARC_COMMAND_HUB_OIDC_ISSUER`, `…_SIGNALING_AUDIENCE` (e.g. `hub://hub_dispatch_1`) |
| Public JWKS | **File-backed only** for this lab slice: `MOREOPENREPEATER_ARC_COMMAND_HUB_JWKS_PATH`. No remote JWKS fetch on the signaling event loop. |
| Signing key | `write_lab_issuer_files(private_harness_dir)` creates mode `0700` / PEM `0600`. Point Hub at `jwks.json` only; keep PEM in the harness. |
| Client trust | Clients verify the Hub cert (hostname + CA / pinned lab CA). Synthetic RF-free only |

In-process pytest injects `jwks_json=lab_jwks()` so fixtures stay self-contained.

**FastAPI** remains dashboard/management for the repeater API. Do not put
real-time signaling or media on FastAPI routes.

## Multi-site, LAN, VPN, no mandatory cloud

Operators may run a **self-hosted Hub** on a LAN or private VPN. Site lists are
configured locally (`MOREOPENREPEATER_ARC_COMMAND_HUB_SITES`). Handsets use
OIDC authorization code + **PKCE S256** against the operator's IdP (or a
self-hosted deployment of the same flow). There is **no** requirement for a
central MOR cloud. Future multi-hub selection uses `selected_hub_id` on
`client.hello` with break-before-make and **no cross-hub TX grant migration**
(ADR 0018).

## Package layout

| Path | Purpose |
| --- | --- |
| `src/arc_command_hub/hub.py` | Parse/validate messages; session + TX lease screening |
| `src/arc_command_hub/signaling_wss.py` | Lab WSS/WS adapter + admission-before-upgrade (#591) |
| `src/arc_command_hub/admission.py` | WSS Bearer gate helpers |
| `src/arc_command_hub/mock_sites.py` | Site-session freshness on Hub monotonic clock |
| `src/arc_command_hub/site_session_control.py` | Lab file/socket control for mock site-session ages (#604) |
| `src/arc_command_hub/runtime.py` | Process-wide shared `MockSiteDirectory` + control thread |
| `src/arc_command_hub/management.py` | Management HTTP only |
| `src/arc_command_hub/main.py` | Optional process entry (`python -m arc_command_hub`) |
| `tests/arc_command_hub/` | Sim + socket tests (no RF / no media) |

## Leases (ADR 0018)

- **Session** (`lease.granted`): 300s wall; heartbeat 2s; two misses revoke; late
  heartbeat does not revive a dead session.
- **Active TX**: TTL **1.0s** on grant and each valid `tx.lease.renew`; clients
  send renews about every **250ms** (cadence only). Hub forwards intent; **core**
  keys RF and enforces TOT.
- After reconnect with session affinity, **TX grants are not restored**; the
  operator must issue fresh hold intent.

## Auth (lab / ADR 0019)

Handsets authenticate with **OIDC + PKCE**; Hub admits **RFC 9068** access JWTs
on the **WSS `Authorization: Bearer`** header before `client.hello`.
`dashboard_token_permitted` stays false. Session lease scopes come from JWT
`mor_arc.scopes` only (least privilege); PTT requires `mor_arc.sites`.

| Lab constant | Example |
| --- | --- |
| Issuer | `https://auth.lab.mor/realms/arc` |
| Audience | `hub://hub_dispatch_1` |
| Claim namespace | `mor_arc.scopes`, `mor_arc.sites` |

Reference verifier: `arc_command_hub.auth.LabJWTVerifier`. Signed fixtures +
`arc_command_hub.lab_tokens`. Wire a self-hosted IdP (Keycloak, etc.) with
the same issuer/audience/claims — **no embedded IdP** in this repo.

Hub↔site machine credentials and **mTLS** remain deferred; mock sites only.

### Mock site-session freshness (#604)

TX screening ages the **latest valid current-site-session update** on the Hub
**monotonic** clock (defaults **5s stale**, **15s offline** per ADR 0018).
Handset signaling (`session.heartbeat`, `directory.subscribe`, etc.) does **not**
assert site liveness. Lab harnesses drive freshness via in-process fixtures or:

| Env | Purpose |
| --- | --- |
| `MOREOPENREPEATER_ARC_COMMAND_HUB_SITE_SESSION_FILE` | Revisioned JSON `{"revision": N, "commands": [{"op":"touch","site_id":"…"}, {"op":"disconnect","site_id":"…"}]}` |
| `MOREOPENREPEATER_ARC_COMMAND_HUB_SITE_SESSION_SOCKET` | Loopback Unix stream; one NDJSON command (or `{"commands":[…]}`) per line |

All WSS connections share one `MockSiteDirectory` so control updates affect TX
deny consistently. Explicit **disconnect** → **offline immediately**. Valid
`tx.lease.renew` stops when the destination becomes stale/offline (mid-hold).

## Pi / production gates (placeholders)

| Gate | Issue / note |
| --- | --- |
| WebRTC CPU/RAM on Pi | #529 |
| Weak-network TX + RF bench | #530; RF-free plan [ptt-isolated-bench-plan.md](arc-command/ptt-isolated-bench-plan.md) (#581) |
| Auth hardening + revoke | #525 |
| Live RF / media profile | Separate PRs + maintainer sign-off |

## Run (lab)

Management only:

```bash
MOREOPENREPEATER_ARC_COMMAND_HUB_ID=hub_dispatch_1 \
MOREOPENREPEATER_ARC_COMMAND_HUB_SITES=site_27175,site_1999 \
python -m arc_command_hub
```

Management port defaults to **9280**. Enable **WSS** signaling (networked lab):

```bash
# Private harness dir (0700) with owner-only PEM (0600); Hub loads public jwks.json only:
#   python -c "from pathlib import Path; from arc_command_hub.lab_tokens import write_lab_issuer_files; \
#     print(write_lab_issuer_files(Path.home()/'.cache/mor-lab-issuer')[0])"
MOREOPENREPEATER_ARC_COMMAND_HUB_SIGNALING=1 \
MOREOPENREPEATER_ARC_COMMAND_HUB_SIGNALING_TRANSPORT=wss \
MOREOPENREPEATER_ARC_COMMAND_HUB_SIGNALING_TLS_CERT=/path/hub.crt \
MOREOPENREPEATER_ARC_COMMAND_HUB_SIGNALING_TLS_KEY=/path/hub.key \
MOREOPENREPEATER_ARC_COMMAND_HUB_OIDC_ISSUER=https://auth.lab.mor/realms/arc \
MOREOPENREPEATER_ARC_COMMAND_HUB_SIGNALING_AUDIENCE=hub://hub_dispatch_1 \
MOREOPENREPEATER_ARC_COMMAND_HUB_JWKS_PATH=$HOME/.cache/mor-lab-issuer/jwks.json \
MOREOPENREPEATER_ARC_COMMAND_HUB_SIGNALING_PORT=9281 \
python -m arc_command_hub
```

Opt-in **clear WS** (tests / loopback only) — still requires file-backed JWKS:

```bash
MOREOPENREPEATER_ARC_COMMAND_HUB_SIGNALING=1 \
MOREOPENREPEATER_ARC_COMMAND_HUB_SIGNALING_CLEAR_WS=1 \
MOREOPENREPEATER_ARC_COMMAND_HUB_SIGNALING_HOST=127.0.0.1 \
MOREOPENREPEATER_ARC_COMMAND_HUB_OIDC_ISSUER=https://auth.lab.mor/realms/arc \
MOREOPENREPEATER_ARC_COMMAND_HUB_SIGNALING_AUDIENCE=hub://hub_dispatch_1 \
MOREOPENREPEATER_ARC_COMMAND_HUB_JWKS_PATH=$HOME/.cache/mor-lab-issuer/jwks.json \
python -m arc_command_hub
```

## Rollback

Stop the Hub process or omit it from Compose/supervision. Core, FastAPI, and PWA
paths are unchanged. No GPIO or PTT controller changes in this slice. Disable
signaling with `MOREOPENREPEATER_ARC_COMMAND_HUB_SIGNALING=0` (default).

## Risks / follow-ups

- WebRTC / Opus media path still stubbed (#529).
- Mock sites do not speak Arc or site API yet.
- Production Hub↔site mTLS and OIDC hardening (#525) remain open.