# Apple Watch independent read spike (#579)

GearBox stage under [ADR 0020](../adr/0020-arc-command-watch-session-ownership-and-transmit.md):
signed-device, RF-free validation of **phone-independent**, **read-only** Hub access
via foreground HTTPS and a Watch-specific OIDC public client.

Parent: [#521](https://github.com/gmisner/moreopenrepeater/issues/521) / epic ARC Command.
Paired companion baseline: [#539](https://github.com/gmisner/moreopenrepeater/issues/539) (ARC-M18).

## Goals

| Goal | Spike deliverable |
| --- | --- |
| Foreground HTTPS to lab/mock Hub | `WatchHTTPSReadSession` + [lab contract](../contracts/arc-command-watch-read-https-lab.md) |
| Watch OIDC PKCE design | This doc + `WatchReadNetworkProfile` / `WatchHTTPSOIDCClient` |
| Credential isolation | Separate public client ID, redirect, and in-memory vault per Watch install |
| Revocation | HTTP 401 on read → wipe credentials (`WatchHTTPSReadSession`) |
| macOS automated tests | Mock `ArcWatchHTTPTransport` (no live URLSession to network in CI) |
| Signed-device matrix | [apple-watch-independent-read-device-matrix.md](apple-watch-independent-read-device-matrix.md) |

## Non-goals (forbidden in #579)

WSS/WebRTC signaling, PTT/microphone, WatchConnectivity TX relay, `src/core/GPIO`, live RF.

## Watch OIDC client profile

Inherits [ADR 0019](../adr/0019-arc-command-authentication-and-network-profiles.md) method
(`oidc.authorization_code.pkce`, PKCE **S256**) with Watch-specific registration:

| Topic | Handset (ADR 0019 MVP) | Watch read spike |
| --- | --- | --- |
| Public client ID | e.g. `arc-command-ios` | **Separate** `arc-command-watch-read` (per deployment) |
| Redirect URI | `com.mor.arccommand:/oauth` | `com.mor.arccommand.watch:/oauth` (lab); production may add associated HTTPS where documented |
| Auth UI | `ASWebAuthenticationSession` (iOS 18+) | watchOS **web-based sign-in** in foreground (Apple independent-app model); implementation lands after this spike — lab uses HTTP-injectable `WatchHTTPSOIDCClient` |
| Refresh storage | Keychain, non-syncing (#525) | Same policy on Watch Keychain when device path lands; spike uses memory-only access token |
| Hub audience | `hub://{hub_id}` | Same audience string; **distinct** session from handset |
| Admission scopes | May include `ptt.request` | **Read spike:** JWT must include only `monitor` and `directory.read` |

PKCE flow (lab):

1. CSPRNG verifier → S256 challenge (`DefaultOIDCAuthClient.makePKCEChallenge`).
2. `OIDCPendingAuthorizationStore` binds verifier/state to **Watch profile ID** (not handset profile).
3. Authorization URL against issuer `/protocol/openid-connect/auth` with Watch `client_id`.
4. Token exchange POST to `/protocol/openid-connect/token` with `code_verifier`.
5. Memory-only access token; Bearer on read snapshot GET only (no WSS upgrade).

## HTTPS read session

```
Watch app (foreground)
  |  GET /.well-known/arc-command-hub.json
  v
Hub HTTPS (lab/mock)
  |  OIDC token (Watch client)
  v
IdP (operator-hosted)
  |  GET /v1/lab/watch/read-snapshot + Bearer
  v
Hub HTTPS → WatchHTTPSReadPayload → ArcWatchSnapshot UI
```

Polling cadence and background behavior are **out of scope** for the feasibility spike;
TN3135 and battery review apply before production polling.

## Code map

| Path | Role |
| --- | --- |
| `apps/ArcCommand/WatchIndependentRead/` | Swift package (#579) |
| `scripts/check-arc-watch-independent-read.sh` | macOS CI |
| `docs/contracts/arc-command-watch-read-https-lab.md` | Lab wire shapes |

## Cross-links

- [ADR 0020 — phone-independent access](../adr/0020-arc-command-watch-session-ownership-and-transmit.md#phone-independent-access)
- [Paired Watch companion feasibility](apple-watch-companion-feasibility.md) (ARC-M18)
- [Device matrix](apple-watch-independent-read-device-matrix.md)

## Rollback

Remove package, docs, and check script per `WatchIndependentRead/README.md`. No production Hub or core change required to revert.