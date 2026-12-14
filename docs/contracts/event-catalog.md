# Event catalog (Stage 2 draft, #228 / #221)

Status: **draft**. Stable dotted names for structured logs and core
transmission events. Variable facts belong in `context` (logs) or message fields,
not in the event name.

## Core transmission messages (`core_event` kinds)

| Name | Meaning |
| --- | --- |
| `tx.started` | Core began a transmission; mints/uses `transmission_id`. |
| `tx.ended` | Transmission finished (`reason`, `duration_s`). |
| `ptt.commanded` | Core changed PTT output intent (`keyed`, `reason`). |
| `ptt.feedback` | Observation after a command (`evidence`, `observed_keyed`). |

GPIO readback does **not** prove RF. Only `current_sense` and `rf_detect` are
independent evidence (`PttFeedback.proves_rf`).

## Structured log events (`LogEvent.event`)

| Name | Typical severity | Notes |
| --- | --- | --- |
| `tx.started` | INFO | Mirror of core start when emitted to logd. |
| `ptt.commanded` | INFO | `context.keyed`, `context.reason`. |
| `ptt.feedback` | INFO | Evidence and observed state in `context`. |
| `tx.ended` | INFO | Duration and end reason in `context`. |
| `log.dropped` | WARNING | Emit-path loss accounting; see [emit-path.md](emit-path.md). |

More names will appear as modules and the collector land; new names are a
**minor** contract change when they only add optional fields.

## Correlation

One `transmission_id` (also `correlation_id` on transmission-scoped events)
ties together `speak.decision`, `tx.*`, `ptt.*` and related log lines. Module
requests such as `speak.request` may use a different `correlation_id` for the
upstream alert until the core accepts and mints `transmission_id`.

Golden example: [telemetry-fixtures.md](telemetry-fixtures.md).