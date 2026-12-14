# Telemetry golden fixtures (Stage 2 draft, #228 / #221)

Status: **draft**, test data only. Nothing in production reads these files.
They support schema/fixture tests and future incident-timeline UI without
claiming hardware verification.

## Weather alert transmission slice

File: `tests/contracts/fixtures/transmission_weather_alert.timeline.json`

A correlated walkthrough:

1. `geo` module `health.report` (upstream OK).
2. `speak.request` from `geo` (weather alert text is message content).
3. Core `speak.decision` (`accepted`, mints `transmission_id`).
4. Core `tx.started` → `ptt.commanded` → `ptt.feedback` → `tx.ended`.
5. Structured log lines (`log_event_ptt_commanded.json`, `log_event_log_dropped.json`).

`transmission_id` is `7e7e7e7e8f8f8f8f9a9a9a9ab0b0b0b0`. PTT feedback sets
`header.request_id` to the `ptt.commanded` `message_id`. The speak request keeps
its own `correlation_id` for the upstream alert URN.

Validation: `tests/contracts/test_telemetry_fixtures.py`.

## Adding slices

Keep each slice small and named. Prefer one `*.timeline.json` manifest plus
JSON files that already map to a Pydantic model. Do not log speak `text` in
log fixtures. Link new slices here and in [event-catalog.md](event-catalog.md).

Parent: [#228](https://github.com/gmisner/moreopenrepeater/issues/228),
[#221](https://github.com/gmisner/moreopenrepeater/issues/221).