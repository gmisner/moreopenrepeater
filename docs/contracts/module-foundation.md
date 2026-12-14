# Module foundation (Stage 4 of #221)

Status: slices 1–2 on `main`; slice 4 (config HTTP) in this PR; slice 3
registry in [#504](https://github.com/gmisner/moreopenrepeater/pull/504).
Issue [#230](https://github.com/gmisner/moreopenrepeater/issues/230).
Contracts from Stage 2; emit/metrics from [emit-path.md](emit-path.md). Slice 1
adds a **fake supervised reference module** and the shared HTTP helper modules
use for `/health` and `/metrics`. Slice 2 wires Alerts & health to poll
configured module TCP health ports. Neither changes core, audio or PTT
behavior.

## What landed

| Piece | Where |
| --- | --- |
| Shared module HTTP (`/health`, `/metrics`, `/manifest`, optional POST) | `contracts.module_http.ModuleHttpServer` |
| Fake reference module | `modules.reference` (`moreopenrepeater-module-reference`) |
| Optional compose profile | `docker/compose.module-reference.yaml` (`--profile module-reference`) |
| Alerts & health TCP poll | `api.service_health` + `MOREOPENREPEATER_MODULE_HEALTH` |
| Tests (crash, hang, restart/reconnect, budget, queue flood, stale speak) | `tests/modules/test_reference.py` |
| Tests (env parse, TCP ok/failed, collect_services append) | `tests/api/test_service_health.py` |
| Reference config values schema (stub) | `contracts.ReferenceModuleConfigValues` → [module_reference_config.v1.json](schema/module_reference_config.v1.json) |
| Module config apply helper | `modules.config_http.ModuleConfigState` |
| Reference `GET/POST /config` (`config.snapshot` / `config.applied`) | `modules.reference` |
| Tests (apply, stale version, secrets refused, wrong module) | `tests/modules/test_reference_config.py`, `tests/modules/test_config_http.py` |

## Behavior

- The reference module declares a `ModuleManifest` (id `reference`, resource
  budget 64 MiB / 50 millicores, `health_port`, contract version matching
  `CONTRACT_VERSION`) and announces it on `GET /manifest`.
- `GET /health` returns a `HealthReport`. `GET /metrics` returns Prometheus
  text from `contracts.Metrics` (including emit drop counters).
- `POST /speak` applies `screen_speak_request` locally (expired / duplicate).
  It does **not** talk to the core and never keys a transmitter. It exists so
  reconnect and stale-command tests have a live endpoint.
- `GET /config` returns the current `config.snapshot` for this module.
  `POST /config` accepts a `ConfigSnapshot` and answers with `config.applied`
  (version checks, no secrets in `values`, typed fields per
  `module_reference_config.v1.json`). The API does not push config yet; this
  path is for lab modules and future delivery wiring.
- Compose profile is optional and off by default. Core and API do not
  `depends_on` it. Docker `restart: unless-stopped` plus the manifest budget
  (`mem_limit` / `cpus`) stand in for supervised restart and resource caps in
  the lab.
- When `compose.module-reference.yaml` is in `COMPOSE_FILE`, the API gets
  `MOREOPENREPEATER_MODULE_HEALTH=reference@module-reference:9199` and the
  Alerts & health page shows a **Reference module** row. Unset → omitted.
  Unreachable → `failed` (2 s timeout). Polling never touches radio paths.

## Fault injection (lab/tests)

| Env | Effect |
| --- | --- |
| `MOREOPENREPEATER_REFERENCE_CRASH_AFTER_S` | Process exits after N seconds |
| `MOREOPENREPEATER_REFERENCE_HANG_HEALTH=1` | `GET /health` never answers |

## Radio safety

No devices, no GPIO, no audio. An outage or crash of this module must not
affect local repeating. Simulation only: do not claim hardware verification
from these tests.

## Follow-ups

- Lifecycle announce to a registry (slice 3, PR #504).
- API-driven config push from saved module settings (after registry lands).
- Crash/hang/restart under real Compose on a Pi; measure CPU/RAM.
- Pilot extraction of one real integration (Stage 5 / #221).
