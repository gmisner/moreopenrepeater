# ArcCommandWatchIndependentRead (#579)

Lab spike for **phone-independent**, **read-only** Watch access: foreground **HTTPS**
to a mock/lab Hub plus a **Watch-specific public OIDC client** (authorization code +
PKCE S256 per [ADR 0019](../../../docs/adr/0019-arc-command-authentication-and-network-profiles.md)
and [ADR 0020](../../../docs/adr/0020-arc-command-watch-session-ownership-and-transmit.md)).

**In scope:** discovery, PKCE token exchange (injectable HTTP), Bearer read snapshot
fetch, credential isolation from the handset vault, revocation on `401`, mapping to
`ArcWatchSnapshot` for shared presentation.

**Out of scope:** WSS/WebRTC, PTT, microphone, WatchConnectivity TX, `src/core/GPIO`, live RF.

## Docs

| Doc | Purpose |
| --- | --- |
| [apple-watch-independent-read-spike.md](../../../docs/arc-command/apple-watch-independent-read-spike.md) | Watch OIDC PKCE design and Hub HTTPS read profile |
| [apple-watch-independent-read-device-matrix.md](../../../docs/arc-command/apple-watch-independent-read-device-matrix.md) | Signed-device Wi‑Fi / cellular matrix (phone unavailable) |
| [arc-command-watch-read-https-lab.md](../../../docs/contracts/arc-command-watch-read-https-lab.md) | Lab wire shapes for discovery + read snapshot |

## Checks

```bash
./scripts/check-arc-watch-independent-read.sh
```

Included in `./scripts/ci/run-arc-macos-swift-checks.sh`.

## Rollback

Remove `apps/ArcCommand/WatchIndependentRead/`, the new docs, `scripts/check-arc-watch-independent-read.sh`,
and its line in `run-arc-macos-swift-checks.sh`. No Hub production, core, or PWA impact.