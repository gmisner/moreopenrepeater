# Module foundation (Stage 4 of #221)

Status: slices 1–4 on `main`; slice 5 (status heartbeat / speak.request.lab) in
this PR. Issue [#230](https://github.com/gmisner/moreopenrepeater/issues/230).
Contracts from Stage 2; emit/metrics from [emit-path.md](emit-path.md). Slice 1
adds a **fake supervised reference module** and the shared HTTP helper modules
use for `/health` and `/metrics`. Slice 2 wires Alerts & health to poll
configured module TCP health ports. Neither changes core, audio or PTT
behavior.

## What landed

| Piece | Where |
| --- | --- |
| Shared module HTTP (`/health`, `/metrics`, `/manifest`, `/status`, optional POST) | `contracts.module_http.ModuleHttpServer` |
| Module status heartbeat (`module.status`) + lab `speak.request` handler | `contracts.ModuleStatus`, `modules.speak_http` |
| Fake reference module | `modules.reference` (`moreopenrepeater-module-reference`) |
| Optional compose profile | `docker/compose.module-reference.yaml` (`--profile module-reference`) |
| Alerts & health TCP poll | `api.service_health` + `MOREOPENREPEATER_MODULE_HEALTH` |
| Tests (crash, hang, restart/reconnect, budget, queue flood, stale speak) | `tests/modules/test_reference.py` |
| Tests (env parse, TCP ok/failed, collect_services append) | `tests/api/test_service_health.py` |
| Lifecycle registry (API in-memory, announce POST, list GET) | `api.module_registry`, `api.routes.modules` |
| Registry announce client (stdlib HTTP) | `contracts.module_registry_client` |
| Reference module registry announce | `MOREOPENREPEATER_MODULE_REGISTRY_URL` on `modules.reference` |
| Tests (announce, restart, unreachable, core autonomy) | `tests/api/test_module_registry.py`, `tests/modules/test_reference.py`, `tests/test_core_registry_autonomy.py` |
| Reference config values schema (stub) | `contracts.ReferenceModuleConfigValues` → [module_reference_config.v1.json](schema/module_reference_config.v1.json) |
| Module config apply helper | `modules.config_http.ModuleConfigState` |
| Reference `GET/POST /config` (`config.snapshot` / `config.applied`) | `modules.reference` |
| Tests (apply, stale version, secrets refused, wrong module) | `tests/modules/test_reference_config.py`, `tests/modules/test_config_http.py` |

## Behavior

- The reference module declares a `ModuleManifest` (id `reference`, resource
  budget 64 MiB / 50 millicores, `health_port`, contract version matching
  `CONTRACT_VERSION`, capabilities including `speak.request.lab`) and announces
  it on `GET /manifest`. `GET /status` returns a lighter `ModuleStatus`
  heartbeat (capabilities, uptime, boot id in the header).
- `GET /health` returns a `HealthReport` (contract, emit-queue checks). `GET /metrics`
  returns Prometheus text from `contracts.Metrics` (including emit drop counters).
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
- Optional modules may **announce** a versioned `ModuleAnnounce` to the API at
  `POST /api/modules/announce` (no dashboard session; reachability is the
  operator's network boundary). The controller never imports the registry.
  `GET /api/modules` (authenticated) lists the latest announce per module id
  and any device-ownership conflicts from `find_device_conflicts`. A failed or
  missing registry does not block module `/health` or local repeating.
- Compose profile sets
  `MOREOPENREPEATER_MODULE_REGISTRY_URL=http://api:8000/api/modules/announce`
  on the reference module. Unset env → no announce attempt.

## Fault injection (lab/tests)

| Env | Effect |
| --- | --- |
| `MOREOPENREPEATER_REFERENCE_CRASH_AFTER_S` | Process exits after N seconds |
| `MOREOPENREPEATER_REFERENCE_HANG_HEALTH=1` | `GET /health` never answers |
| `MOREOPENREPEATER_MODULE_REGISTRY_URL` | After start, POST `module.announce` to this URL (2 s timeout; log on failure) |

## Radio safety

No devices, no GPIO, no audio. An outage or crash of this module must not
affect local repeating. Simulation only: do not claim hardware verification
from these tests.

## Follow-ups

- API-driven config push from saved module settings (after registry lands).
- Crash/hang/restart under real Compose on a Pi; measure CPU/RAM.
- Pilot extraction of one real integration (Stage 5 / #221).
