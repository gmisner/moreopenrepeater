# Redaction filter (Stage 2 draft, #228 / #221)

Status: **draft**. Implemented in `src/contracts/redaction.py` and applied when
`LogEvent` and `StructuredError` objects are built. Not wired into production
log paths yet. Design context: draft [ADR 0005](https://github.com/gmisner/moreopenrepeater/pull/226) (not accepted).

## Purpose

Collectors, dashboards and support bundles must not store credentials, tokens,
PINs, message text, DTMF digits or precise station location by default. The
filter is a shared safety net at contract boundaries so senders cannot forget
to strip sensitive fields.

## Rules

| Input | Output |
| --- | --- |
| Key names that denote secrets (password, token, pin, api_key, …) | `[redacted]` |
| Message/audio content keys (text, transcript, dtmf_digits, …) | `[omitted]` |
| Latitude/longitude numbers | Rounded to one decimal (~11 km) |
| Maidenhead grid | First four characters |
| `Bearer …`, `user:pass@host`, `password=…` inside strings | Masked in place |
| Non-JSON values (objects, callables) | Type placeholder, never `repr()` |
| Nesting | Max depth 6, 50 items per mapping, 500 chars per string |

Hardware pin numbers and descriptive keys (`gpio_pin`, `content_type`,
`error_message`) stay readable. A bare `key` or `session` is redacted only when
it names what is secret (`ssh_key`, `session_id`), not when it modifies
another word (`session_count`).

Empty secret strings and `null` stay empty so "unset" stays visible.

## Tests

- Unit rules: `tests/contracts/test_redaction.py`
- Construction on `LogEvent`: `tests/contracts/test_envelope.py`
- Example structured log lines (no secrets): `tests/contracts/fixtures/log_event_*.json`

## Non-goals

- Key-name redaction does not excuse logging secrets under innocent keys.
- Audio capture and full message bodies are opt-in elsewhere; this filter does
  not enable them.