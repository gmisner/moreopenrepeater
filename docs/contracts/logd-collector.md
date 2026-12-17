# logd collector boundary (Stage 6 slice 1 of #221)

Status: **draft inventory and contracts**. Issue
[#232](https://github.com/gmisner/moreopenrepeater/issues/232). Parent epic
[#221](https://github.com/gmisner/moreopenrepeater/issues/221).

Nothing in this slice changes core audio, PTT or hardware behavior. Validation
here is **simulation only** (unit tests and documented fixtures).

Design context: logging safety rules in `AGENTS.md`, operator docs in
[`docs/docker.md`](../docker.md), emit path in [emit-path.md](emit-path.md),
and the structured event model in [log_event.v1.json](schema/log_event.v1.json).
Draft runtime ADR 0005 is tracked in PR #226 (not merged in this slice).

## What already exists on `main`

Stage 3 ([#229](https://github.com/gmisner/moreopenrepeater/issues/229)) landed
most of the collector, Log Explorer plumbing and support-bundle hooks. Stage 6
work is documentation, contract tightening and follow-ups — not a greenfield
build.

| Area | Where | Notes |
| --- | --- | --- |
| **Collector process** | `src/logd/` (`main`, `server`, `store`, `critical`, `query`) | Unix datagram intake, bounded queue, batched SQLite writes, HTTP-over-Unix query socket |
| **Compose / image** | `docker/Dockerfile.logd`, `compose.yaml`, `docker/logd.env.example` | No network, read-only root, core/API do not `depends_on` logd (`tests/logd/test_compose.py`) |
| **Production logging sink** | `src/observability/handlers.py` (`CollectorHandler`) | `emit` is `put_nowait` on a bounded queue; sender thread uses nonblocking `sendto` |
| **Stage 2 emit prototype** | `src/contracts/emit.py` (`UnixDatagramSink`) | Not wired into the controller; Pi benchmark still pending per emit-path |
| **Log Explorer (dashboard)** | `frontend/src/pages/LogHistory.tsx`, `src/api/routes/log_history.py`, `src/api/log_history.py` | Proxies `GET /api/log-history/*` to logd query socket; degrades when collector is down |
| **Support bundle** | `src/api/support_bundle.py` | `event-history.json`: last 500 warnings+, stats, gaps (redacted at ingest) |
| **Contracts** | `contracts.LogEvent` + [log_event.v1.json](schema/log_event.v1.json) | Intake wire format is one JSON line per datagram |
| **Tests** | `tests/logd/`, `tests/api/test_log_history.py`, `tests/observability/test_event_handlers.py` | Queue overflow, writer failures, compose isolation, nonblocking sender |

### Radio safety (already enforced in code)

- Senders never wait on the collector: bounded queues, nonblocking datagrams,
  drops counted and reported (`logging.dropped`, gap rows, collector overflow).
- Queries run in a thread pool with deadlines; a slow store returns 503, not a
  blocked repeater process.
- Collector failure or full disk must not stall repeating; removing `logd` from
  compose leaves stdout logging and the live log stream.

## Collector boundary (draft)

Three surfaces: **intake** (writers → logd), **query** (logd → API/dashboard),
and **support export** (API reads query, writes zip). Transport choices beyond
Unix sockets on a shared volume stay **owner-gated** (#226); this doc describes
what is implemented today.

### 1. Event intake (Unix datagram)

| Item | Rule |
| --- | --- |
| Socket | `MOREOPENREPEATER_LOGD_SOCKET` (default `/run/logd/events.sock`), `SOCK_DGRAM` |
| Payload | One UTF-8 JSON object per datagram, same fields as `LogEvent` / [log_event.v1.json](schema/log_event.v1.json) |
| Max size | 64 KiB at collector (`logd.server.MAX_DATAGRAM`); production `CollectorHandler` caps at 60 KiB |
| Ordering | Per-module `boot_id` + `seq`; collector records `sequence_gap`, `restart`, `reported_drop`, `quota_pruned`, `collector_overflow` |
| Backpressure | Kernel datagram queue + collector memory queue (`QUEUE_SIZE` 5000); overflow → drop + `collector_overflow` gap |
| Secrets / content | Redaction happens in the sender before JSON; intake rejects invalid JSON and oversize datagrams |

See [emit-path.md](emit-path.md) for the parallel Stage 2 `Emitter` / drain-thread
design (not production yet).

### 2. Query API (HTTP/1.1 over Unix stream)

Socket: `MOREOPENREPEATER_LOGD_QUERY_SOCKET` (default `/run/logd/query.sock`).
**GET only.** JSON bodies; `Cache-Control: no-store`.

| Path | Purpose |
| --- | --- |
| `GET /health` | Collector liveness and load (`state`, `queue`) |
| `GET /stats` | Store quotas/retention plus collector counters |
| `GET /gaps?limit=` | Known holes in the record (newest first) |
| `GET /events?...` | Searchable event page (filters mirror `python -m logd.query`) |

Draft response shapes (version 1) live in `docs/contracts/schema/logd_*.v1.json`
and example payloads in `docs/contracts/fixtures/logd/`. A test validates live
collector responses against those schemas (simulation).

Query limits: page size ≤ 1000 (`MAX_PAGE`); request line ≤ 8 KiB; connection
deadline 10 s; at most 8 concurrent query connections.

### 3. Support bundle slice

When configured, `support_bundle` calls the same query socket (via
`LogHistory`) and embeds:

- `event-history.json` — `available`, optional `reason`, `stats`, `gaps`,
  `events` (warnings and worse, newest first, cap 500)
- No raw audio, message bodies beyond what `LogEvent` already carries
  (redacted), or credentials

Container-only facts (restart counts, OOMKilled, etc.) are described in
`docs/docker.md`; host helper wiring is **out of scope** for this slice.

## Stage 6 remaining work (not in this PR)

- [ ] Owner approval / merge of ADR 0005 (#226) before irreversible transport
- [ ] Pi benchmarks for `contracts.Emitter` on smallest supported hardware
- [ ] Wire production controller/audio to `Emitter` or equivalent (only after
      benchmark gate)
- [ ] Log Explorer: incident timeline UX, per-module runtime level changes,
      in-memory DEBUG flight recorder in dashboard
- [ ] Support bundle: container restart/health history via host helper (no
      `docker.sock` on the API)
- [ ] `--protect-sd` operator messaging in UI when `stats.volatile` is true
- [ ] Retention defaults (14 / 30 days) endurance testing on Pi storage
- [ ] Consumers: SSE, MCP, HTTPS shipping, `/metrics` — align drop semantics

## Related commands

```bash
# Search from the logd container
docker compose exec logd python -m logd.query --min-severity warning --stats

# API (authenticated)
curl -sS --unix-socket …/query.sock http://logd/stats | jq .
```