# ARC Command client conformance harness (draft)

Status: simulation only ([#523](https://github.com/gmisner/moreopenrepeater/issues/523)).
Implementation: `tests/contracts/test_arc_command_client.py`.

| Case ID | Validates |
| --- | --- |
| ACC-C-001 | Golden `client.hello` / `hub.welcome` JSON round-trip |
| ACC-C-002 | `is_protocol_compatible` major/minor rules |
| ACC-C-003 | `negotiate_media` codec overlap |
| ACC-C-004 | `screen_tx_request` expiry → `expired` |
| ACC-C-005 | `screen_tx_request` idempotency → `duplicate` |
| ACC-C-006 | `ReplayGuard` rejects duplicate `wire_nonce` |
| ACC-C-007 | `LeaseRegistry` expiry and missed heartbeats |
| ACC-C-008 | Reconnect simulation: `revoke_all` → TX denied (`lease.invalid`) |
| ACC-C-009 | Malformed JSON / wrong `kind` → validation error |
| ACC-C-010 | `parse_arc_command_message` matches published schema shape check |

Not an App Store cert suite and not RF verification.