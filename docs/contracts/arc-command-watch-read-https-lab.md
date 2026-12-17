# ARC Command Watch read — HTTPS lab profile (draft)

Status: **lab spike** — [#579](https://github.com/gmisner/moreopenrepeater/issues/579),
[ADR 0020](../adr/0020-arc-command-watch-session-ownership-and-transmit.md). Not a
production Hub contract. No WSS/WebRTC, PTT, or media on this profile.

## Purpose

Phone-independent Watch **read** uses foreground **HTTPS** only. The Watch is a
**separate public OIDC client** (ADR 0019 / ADR 0020) with its own credentials and
Hub session. The iPhone may remain paired but is treated as unavailable for data
plane purposes in this spike.

## Discovery

`GET {hub_base}/.well-known/arc-command-hub.json`

| Field | Type | Notes |
| --- | --- | --- |
| `hub_id` | string | Must match profile `expected_hub_id` |
| `oidc_issuer` | URL | Must match profile issuer (mix-up defense) |
| `watch_read_snapshot_path` | string | Relative path for read polling (no signaling URL required on Watch) |

Example: [arc_watch_hub_discovery.json](../../apps/ArcCommand/WatchIndependentRead/Tests/ArcCommandWatchIndependentReadTests/Fixtures/arc_watch_hub_discovery.json)

## Authentication

Standard OIDC authorization code + **PKCE S256** (`oidc.authorization_code.pkce`).

| Parameter | Watch spike value |
| --- | --- |
| Public client ID | Distinct from handset, e.g. `arc-command-watch-read` |
| Redirect | App-controlled; lab `com.mor.arccommand.watch:/oauth` |
| Scopes | `openid`, `profile`; Hub admission scopes via JWT `mor_arc.scopes` (`monitor`, `directory.read` only — **no** `ptt.request`) |
| Token endpoint | `{issuer}/protocol/openid-connect/token` |

Production presentation uses watchOS sign-in (see [apple-watch-independent-read-spike.md](../arc-command/apple-watch-independent-read-spike.md)). macOS CI uses injectable HTTP mocks.

## Read snapshot

`GET {hub_base}/{watch_read_snapshot_path}` with `Authorization: Bearer {access_token}`.

| HTTP | Client behavior |
| --- | --- |
| 2xx | Decode body → map to `ArcWatchSnapshot` for UI |
| 401 / 403 | Fail closed: wipe Watch vault, mark session revoked |

Body shape: [arc_watch_read_snapshot.json](../../apps/ArcCommand/WatchIndependentRead/Tests/ArcCommandWatchIndependentReadTests/Fixtures/arc_watch_read_snapshot.json)

## Isolation invariants

- Watch `SessionCredentialVault` instance is **not** shared with the iPhone app process storage.
- Watch session ID and lease state are independent of handset WSS session.
- Hub must not admit Watch JWTs with TX-capable scopes in this profile.

## Implementation

Swift package `ArcCommandWatchIndependentRead` (`WatchHTTPSReadSession`, `WatchHTTPSOIDCClient`).
Checks: `./scripts/check-arc-watch-independent-read.sh`.