# ARC Command PTT — isolated RF-free bench plan

Status: **draft** — GearBox approved advancing [#530](https://github.com/gmisner/moreopenrepeater/issues/530) bench work via [#581](https://github.com/gmisner/moreopenrepeater/issues/581). **This plan is RF-free first.** Live on-air validation requires separate Architect approval and is **out of scope** for the docs-first PR that introduces this file.

Normative arbitration behavior: [ptt-arbitration-contract.md](./ptt-arbitration-contract.md). Wire shapes: ADR [0018](../adr/0018-arc-command-handset-hub-protocol.md), [arc-command-client.md](../contracts/arc-command-client.md). Parent epic [#521](https://github.com/gmisner/moreopenrepeater/issues/521) / [#221](https://github.com/gmisner/moreopenrepeater/issues/221).

## Approval gates

| Stage | What runs | RF / GPIO | Maintainer approval |
| --- | --- | --- | --- |
| **A — Simulation** (landed #570) | `SimulatedCorePTTArbiter`, `MockArcCommandHub`, Swift tests | None | N/A (CI) |
| **B — RF-free bench** (this plan) | Signed handset + lab Hub path; optional core/site process on bench Pi; **dummy load** or **software-only** PTT path | **No live RF.** PTT may deassert into known-safe hardware only after written bench setup sign-off. **GPIO writes are not proof of on-air transmission.** | Required before any bench Pi wiring beyond simulation |
| **C — Carrier-evidence bench** | Same as B plus independent **carrier/COS** or monitored-receiver trace | Still **no** intentional radiation without ham authorization; dummy load strongly preferred | Required; numeric lease-loss budget signed pre-trial |
| **D — Live RF** | On-air checks | Authorized station, separate plan | **Not approved** in #581 |

Local repeating, IDs, timeout handling, and fail-safe unkey must remain correct when the Hub, dashboard, or handset paths fail ([#221](../../AGENTS.md)).

## Isolation boundaries

**In scope for RF-free bench:**

- Correlating **control-plane** PTT events (`tx.request`, `tx.lease.renew`, `tx.release`, `tx.decision`, session revoke) with **commanded PTT** (when hardware is connected) and, when available, **independent** carrier/COS feedback.
- Measuring **fail-safe unkey** intervals: lease TTL miss, operator release, session/WSS loss, hub crash, handset crash, weak-network renewal loss.
- Weak-link behavior using lab instrumentation (latency, drop, queue loss) without claiming RF proof.

**Out of scope until later PRs / gates:**

- Production WebRTC media profile (#529).
- Live RF or radiated power claims.
- Multi-hub grant migration.
- Treating Hub signaling success as RF confirmation.

## Bench topology (RF-free)

```text
  Handset (Operator / iPad lab)          Lab Hub              Site core (bench Pi or sim)
  ┌─────────────────────────┐    ┌──────────────┐    ┌────────────────────────────┐
  │ ArcPTTHoldController    │    │ Mock or proc │    │ Real core TX lease + PTT   │
  │ + session coordinator   │◄──►│ Hub WSS JSON │◄──►│ **or** SimulatedCorePTT    │
  └───────────┬─────────────┘    └──────────────┘    └───────────┬────────────────┘
              │                                                    │
              │  ArcDiagnostics / packet capture (opt.)            │ PTT line → dummy load
              │                                                    │ + carrier monitor (opt.)
              ▼                                                    ▼
        Event log (shared monotonic clock)              Independent RF feedback (optional)
```

**Minimum RF-free configuration:** handset ↔ in-process or process-separated `MockArcCommandHub` with `LabInstrumentedSignalingTransport` (see weak-network section). No repeater GPIO required.

**Hardware-adjacent RF-free configuration:** bench Pi runs site core with radio into **dummy load** (or PTT isolated with no PA enable). A second receiver, RF detector, or rig **COS/carrier** output feeds the logging rig — not the GPIO that commanded PTT.

## Instrumentation

### Control-plane timeline (required)

Record every event below with **one shared monotonic clock** (UTC wall time plus monotonic `elapsed_since_origin` recommended). Include `grant_id`, `session_affinity_id`, `header.seq`, `idempotency_key`, and Hub session generation where present.

| Event source | Record when |
| --- | --- |
| Handset | Touch down/up; `requesting` / `granted` / `idle` UI state; renew pump send; local cancel |
| Signaling capture | `tx.request`, `tx.lease.renew`, `tx.release` egress and ingress; `tx.decision`; session `lease.revoked` / disconnect |
| Core (sim or bench) | Grant/deny/revoke; TTL deadline arm/clear; watchdog firing; **commanded** PTT assert/deassert timestamp |
| Independent feedback (when present) | Carrier on/off or COS edge — **labeled `rf_feedback`**, never `rf_proof_from_gpio` |

**Correlation:** Each trial gets a `trial_id` and optional `fault_injection_tag`. Align traces with the contract’s fault marker: last valid core acceptance of renew (or grant), watchdog deadline, and first observed deassert or carrier drop.

Redact secrets and omit audio/message content per [redaction.md](../contracts/redaction.md). Structured events should use versioned kinds and correlation IDs consistent with #221 observability guidance.

### Grant / renew / release vs RF feedback

| Observation | Meaning for bench |
| --- | --- |
| `tx.decision` `granted` | Operator **may** transmit per core policy; **not** on-air proof |
| Accepted renew (lab: `ArcLabLeaseRenewalConfirming`; future: `tx.lease.ack`) | Lease deadline reset to **receipt + 1.0 s**; still not RF proof |
| `tx.release` or `tx.decision` `released` / `revoked` | Intent to unkey; measure time to commanded PTT off and separately to carrier off |
| Carrier/COS remains high after revoke + budget | **Fail** — stuck-TX class defect; capture full trace |
| Renew arrives after terminal TX state | Must not extend lease; log as policy violation if it does |

GPIO or VOX line transitions are **commanded PTT** evidence only. **On-air** evidence requires independent feedback (receiver, spectrum tap on dummy load, rig-reported carrier when calibrated). Document detector threshold, uncertainty, and rig firmware build in the trial record.

## Fail-safe unkey timing

Targets and allowance structure are defined in [ptt-arbitration-contract.md](./ptt-arbitration-contract.md#authority-and-fail-safe). Bench work **fills the numeric margin** (fixed scheduling allowance) and produces p95/max distributions.

### Scenarios (measure each separately)

| ID | Fault | Start marker | End markers (both when hardware present) |
| --- | --- | --- | --- |
| F1 | Lease TTL miss (renew blocked or lost) | Last valid renew acceptance | Commanded PTT off; carrier off |
| F2 | Operator release while granted | `tx.release` accepted | Commanded PTT off; carrier off |
| F3 | WSS drop mid-TX | Transport loss detected at core/session layer | Same as F1 |
| F4 | Session heartbeat miss (2×) | Second miss | Unkey + `tx.decision` `revoked` if applicable |
| F5 | Hub process crash | SIGKILL or supervisor stop | Core TTL unkey without Hub |
| F6 | Handset crash / force quit | Process death while `granted` | Core TTL unkey; **no** TX after relaunch without new hold |
| F7 | Touch cancel before grant | Cancel before `tx.decision` | Remains idle; no orphan keyed state |
| F8 | Late grant after cancel | `tx.decision` `granted` after cancel | Handset idle; no keyed state |

**Pass criteria (pre-approval):** For F1–F6, time from start marker to commanded PTT off ≤ **1.0 s** after last valid renew acceptance **plus** the signed fixed allowance. Carrier off may trail within documented RF tail; if carrier outlives allowance, file defect — do not widen the budget silently.

**Post-fault renew:** After F1/F3/F5/F6, queued renews must not revive a terminal grant; finger still down must **not** resume TX without a new `tx.request`.

### Trial record (copy per run)

| Field | Value |
| --- | --- |
| `trial_id` | |
| `scenario_id` | F1–F8 |
| `rig/build` | core commit, hub mode (mock/process), handset build |
| `network_profile` | baseline / weak (see below) |
| `last_valid_renew_mono` | |
| `watchdog_deadline_mono` | |
| `commanded_ptt_off_mono` | |
| `carrier_off_mono` | or `n/a` |
| `delta_ms` | computed |
| `pass` | Y/N |
| `notes` | |

Maintain ≥ 30 trials per scenario for initial sign-off; attach failures as issues with traces, not audio.

## Weak-network matrix

Use in-memory lab wiring first (`LabInstrumentedSignalingTransport` in ClientSDK) to avoid RF entirely. Parameters mirror diagnostic tests: one-way latency, receive drop probability, send queue drops.

| Profile | `oneWayLatencyMs` | `receiveDropProbability` | `sendQueueDrops` | Intent |
| --- | ---: | ---: | ---: | --- |
| **baseline** | 0–5 | 0 | 0 | Control |
| **laggy** | 150 | 0 | 0 | Renew arrives near TTL |
| **lossy** | 20 | 0.05 | 0 | Gap renewals; must unkey by F1 |
| **burst** | 10 | 0 | 5 | Renew burst dropped; no lease extension from unsent frames |
| **partition** | n/a | 1.0 (after grant) | n/a | WSS partition → F3 |

For each profile, run sustained hold with renew pump, single hold past first TTL without renew, and disconnect mid-TX. Expect: no auto-TX after reconnect; `granted` UI only after fresh `tx.decision`; busy contention unchanged.

Signed-device optional rows (physical Wi‑Fi / cellular throttling) belong in a maintainer runbook appendix — record iOS version, interface, and whether throttling was OS Settings or lab proxy. Still **no live RF** required for those rows.

## Fault injection catalog

Align with [ptt-arbitration-contract.md](./ptt-arbitration-contract.md#test-plan-simulation) simulation tests plus bench-only injections:

| Injection | Tooling |
| --- | --- |
| Stale `header.seq` / replay nonce | Mock Hub / scripted client frames |
| Duplicate `idempotency_key` | SDK tests + Hub conformance |
| Second operator `tx.busy` | Two coordinators, one hub |
| Core `revokeActiveGrant` | `SimulatedCorePTTArbiter` or bench API |
| Renew sender freshness violation | Timestamp `header.emitted_at` in lab |
| IdP/session revoke | Lab JWT expiry or Hub session revoke |

Automated gate: `./scripts/check-arc-ptt.sh` (Swift `PTTArbitration` filter). Extend bench checklists in future PRs; do not block this doc on new scripts.

## Phased deliverables

| PR / issue | Content |
| --- | --- |
| **Docs (this file)** | Plan, instrumentation, matrices, timing methodology |
| Follow-on | Maintainer-signed trial results JSON/CSV; optional `check-arc-ptt-bench.sh` wrapper |
| #529 | Media load — separate from PTT unkey |
| Live RF | New approval + on-air runbook |

## Rollback

Stop lab Hub process or revert to mock-only handset sessions. Bench Pi: restore prior core config; remove dummy-load wiring. No change to autonomous repeater behavior when ARC Command is absent.

## Related

- [ptt-arbitration-contract.md](./ptt-arbitration-contract.md) — arbitration rules and simulation test plan
- [arc-command-hub.md](../arc-command-hub.md) — Hub sidecar lab scaffold
- `apps/ArcCommand/ClientSDK` — `MockArcCommandHub`, `SimulatedCorePTTArbiter`, `LabInstrumentedSignalingTransport`, `ArcPTTHoldController`
- ADR [0020](../adr/0020-arc-command-watch-session-ownership-and-transmit.md) — Watch TX evidence gates
- [#530](https://github.com/gmisner/moreopenrepeater/issues/530), [#581](https://github.com/gmisner/moreopenrepeater/issues/581)