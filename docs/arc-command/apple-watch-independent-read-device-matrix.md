# Watch independent read — signed device / network matrix (#579)

Status: **plan + SIMULATED columns filled** from macOS Swift tests. **DEVICE** cells
require maintainer bench with iPhone unavailable (powered off, out of range, or
airplane mode) per [ADR 0020](../adr/0020-arc-command-watch-session-ownership-and-transmit.md)
independent-access gate.

Issue: [#579](https://github.com/gmisner/moreopenrepeater/issues/579).
Lab contract: [arc-command-watch-read-https-lab.md](../contracts/arc-command-watch-read-https-lab.md).

## Preconditions (all DEVICE rows)

- watchOS 11+ cellular-capable Apple Watch, signed with team provisioning matching Watch app ID.
- Watch app uses **Watch public OIDC client**; handset app uses **different** client ID (credential isolation).
- Hub and IdP reachable from Watch path under test (club LAN, VPN, or Internet as configured).
- **iPhone unavailable:** powered off, or airplane mode + out of Bluetooth range, or left at home while Watch on cellular.
- No PTT/mic/WatchConnectivity TX exercised in this matrix.

## Matrix

| ID | Watch network | Phone state | Discovery HTTPS | OIDC sign-in (Watch) | Read snapshot GET | Session independent of phone | Evidence |
| --- | --- | --- | --- | --- | --- | --- | --- |
| W1 | Wi‑Fi (same LAN as Hub) | Unavailable | Required pass | Required pass | Fresh 2xx body | Separate Bearer/session from handset | SIMULATED (`WatchHTTPSReadTests`) |
| W2 | Wi‑Fi (same LAN as Hub) | Unavailable | Required pass | Required pass | 401 → vault wiped | Revocation independent of phone | SIMULATED (`readSnapshot401RevokesWatchSession`) |
| W3 | Cellular (LTE) | Unavailable | Required pass | Required pass | Fresh 2xx body | Handset logged out or idle does not supply Watch data | DEVICE |
| W4 | Cellular (LTE), weak signal | Unavailable | Required pass | Required pass | Timeouts surfaced; no stale TX UI (read-only) | N/A (no TX) | DEVICE |
| W5 | Wi‑Fi → cellular handoff mid-session | Unavailable | Re-discovery allowed | Token still valid within TTL | Resume polling after path change | Same Watch session ID until revoke/expiry | DEVICE |
| W6 | Cellular | Paired but in-range (control) | Pass | Pass | 2xx | Watch data **not** sourced from WatchConnectivity | DEVICE |
| W7 | Wi‑Fi | Unavailable | TLS trust change → re-enroll | Forced re-auth | No read until trust tuple matches | Per ADR 0019 trust-tuple rules | DEVICE |

## SIMULATED coverage (macOS)

```bash
./scripts/check-arc-watch-independent-read.sh
```

Exercises: Watch OIDC auth URL shape (S256, Watch client ID), isolated vaults, full
mock HTTP path discovery → token → read snapshot, and 401 revocation.

## DEVICE recording template

For each DEVICE row, record in the issue or PR:

- Watch model / watchOS build
- Hub base URL class (LAN / VPN / public)
- IdP issuer
- Phone state evidence (e.g. powered off)
- Timestamped screenshot or concise log line (redact tokens)
- Pass / fail / blocked

## Related

- [apple-watch-independent-read-spike.md](apple-watch-independent-read-spike.md)
- [apple-watch-companion-device-runbook.md](apple-watch-companion-device-runbook.md) (paired read-only — different profile)