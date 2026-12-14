# ARC Command client conformance harness (draft v0.1)

Status: simulation only ([#523](https://github.com/gmisner/moreopenrepeater/issues/523)).
Implementation: `tests/contracts/test_arc_command_client.py`.

| Case ID | Validates |
| --- | --- |
| ACC-C-001 | Golden `client.hello` / `hub.welcome` JSON round-trip |
| ACC-C-002 | `is_protocol_compatible` major/minor rules |
| ACC-C-003 | `negotiate_media` codec overlap + WebRTC transport |
| ACC-C-004 | `screen_tx_request` expiry → `expired` |
| ACC-C-005 | `screen_tx_request` idempotency → `duplicate` |
| ACC-C-006 | `ReplayGuard` rejects duplicate `wire_nonce` |
| ACC-C-007 | `LeaseRegistry` session lease heartbeat misses (2×2s) |
| ACC-C-008 | Reconnect `revoke_all` → `lease.invalid` |
| ACC-C-009 | Malformed JSON / wrong `kind` → validation error |
| ACC-C-010 | Published schema discriminator kinds |
| ACC-C-011 | `channel_state_from_last_seen` stale (5s) / offline (15s) / disconnect |
| ACC-C-012 | Stale/offline channel → TX denied (`tx.destination_*`) |
| ACC-C-013 | `ActiveTxLeaseRegistry` 1s TTL on issue + renew; 250ms cadence constant only |
| ACC-C-014 | `SpeakerIdentity.speaker_ref` opaque namespace pattern |
| ACC-C-015 | `client_auth_method_allowed` rejects dashboard token paths |
| ACC-C-016 | `hub.welcome` auth policy `dashboard_token_permitted` is false |
| ACC-C-017 | Default `screen_tx_request` denies without explicit channel freshness |
| ACC-C-018 | Late session heartbeat does not revive after 2× missed intervals |
| ACC-C-019 | TX lease renew after expiry denied; duplicate renew extends TTL by 1s |
| ACC-C-020 | `channel_state_from_site_session_age` monotonic hub age thresholds |

Not RF or App Store certification.