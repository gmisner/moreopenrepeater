# ARC Command PTT — isolated RF-free bench plan

Status: **draft** — [#581](https://github.com/gmisner/moreopenrepeater/issues/581) advances [#530](https://github.com/gmisner/moreopenrepeater/issues/530) with **RF-free** evidence only. Normative arbitration: [ptt-arbitration-contract.md](./ptt-arbitration-contract.md). Wire shapes: ADR [0018](../adr/0018-arc-command-handset-hub-protocol.md), [arc-command-client.md](../contracts/arc-command-client.md). Parent [#521](https://github.com/gmisner/moreopenrepeater/issues/521) / [#221](https://github.com/gmisner/moreopenrepeater/issues/221).

**Architect scope for this plan (#581):** `MockArcCommandHub` (or equivalent lab Hub) plus an **isolated PTT output fixture** with **independent electrical feedback** and timestamped records of fault injection, lease expiry, and PTT deassertion. Report **what the fixture measured**; fixture readings are **not** carrier-off proof, RF validation, or on-air confirmation.

## Approval gates (do not skip)

| Gate | Action | Who signs before work |
| --- | --- | --- |
| **G0 — Pass budgets** | Written numeric pass/fail budgets (start markers, end markers, fixed allowance, trial count) | GearBox + Architect **before** any capture run |
| **G1 — RF-free fixture bench** (#581) | Mock Hub + handset/core path; PTT routed to **fixture** (open load, LED/optocoupler sense, scope tap on **PTT line only**) | Maintainer setup sign-off; **no** transmitter energization required |
| **G2 — Energized transmitter** | Any path that keys RF stages, applies HT, or draws PA current — **including dummy/isolated load** | **Separate explicit GearBox approval** (not in #581 docs PR) |
| **G3 — Live / on-air** | Radiated or licensed on-air checks | **Another approval** after G1 bench review and Architect review of captured evidence |

Live RF, energized transmitters, and on-air validation are **out of scope** for the docs-first PR that introduces this file and for #581 until the matching gate is signed.

Local repeating, IDs, timeout handling, and fail-safe unkey must remain correct when Hub, dashboard, or handset paths fail ([#221](../../AGENTS.md)).

## What #581 includes

| In scope | Out of scope (later gates) |
| --- | --- |
| Control-plane timeline: grant, renew, release, revoke, session loss | Production WebRTC media profile (#529) |
| Mock Hub + `LabInstrumentedSignalingTransport` weak-network matrix | Multi-hub grant migration |
| Fixture **electrical** feedback correlated on a shared clock | Treating Hub `tx.decision` as RF proof |
| Timestamped fault / expiry / **deassertion** evidence | **Carrier-off**, COS, receiver, or spectrum claims |
| Pre-agreed pass budgets applied to recorded deltas | GPIO or fixture level interpreted as “RF OK” |

## Bench topology (RF-free, #581)

```text
  Handset                         Mock Hub                    Core (sim or bench process)
  ┌──────────────────┐           ┌─────────────┐             ┌─────────────────────────┐
  │ PTT hold + renew │◄──WSS────►│ Lab Hub     │◄───────────►│ TX lease watchdog        │
  └────────┬─────────┘           └─────────────┘             └───────────┬─────────────┘
           │                                                              │
           │ signaling + diagnostics log                                   │ PTT OUT ──►
           ▼                                                              ▼
     trial_id, fault_tag, mono clock                          ┌─────────────────────────┐
                                                              │ Isolated PTT fixture     │
                                                              │ (no TX energization G1)  │
                                                              └───────────┬─────────────┘
                                                                          │
                                                                          ▼
                                                              Independent electrical sense
                                                              (e.g. opto across PTT loop)
                                                              → fixture_feedback_* timestamps
```

**G1 minimum (no site GPIO):** handset ↔ `MockArcCommandHub` ↔ `SimulatedCorePTTArbiter`; fixture replaced by **simulated** deassertion timestamps from the arbiter (simulation stage A — CI via `./scripts/check-arc-ptt.sh`).

**G1 hardware-adjacent (still RF-free):** core/command path drives **only** the fixture input (open-collector/GPIO into fixture, not into a keyed radio). Independent sense records **fixture loop** assert/deassert. Do **not** connect fixture output to a transmitter unless **G2** is approved.

## Pass budgets (agree before capture)

Budgets are **not** inferred from trial data. Freeze a one-page **budget sheet** (issue comment or signed doc) before the first counted trial.

| Budget field | Example content (illustrative — replace at G0) |
| --- | --- |
| Scenarios | F1–F8 subset approved for this campaign |
| Start marker | e.g. last valid renew acceptance monotonic time |
| End marker (primary) | First **commanded deassert** or core watchdog unkey event |
| End marker (fixture) | First `fixture_feedback_deassert` — **record only**; pass/fail unless G0 explicitly ties a budget to it |
| Lease-loss ceiling | Contract draft: ≤ **1.0 s** after last valid renew acceptance + **signed fixed allowance** |
| Trials per scenario | e.g. ≥ 30 |
| Weak-network profiles | Rows from matrix below included/excluded |

If fixture feedback lags commanded deassert, log both deltas; **do not** relabel fixture delay as RF tail or carrier-off.

## Instrumentation

### Required timeline fields

One shared **monotonic** clock plus UTC for export. Per trial: `trial_id`, `scenario_id`, `fault_injection_tag`, `budget_sheet_revision`.

| Source | Events |
| --- | --- |
| Handset | Touch down/up; UI `requesting` / `granted` / `idle`; renew sends; cancel |
| Signaling | `tx.request`, `tx.lease.renew`, `tx.release`, `tx.decision`, session revoke/disconnect |
| Core | Grant/deny/revoke; TTL arm/clear; watchdog fire; **commanded** assert/deassert |
| Fault / expiry | Injected fault time; lease expiry deadline; `tx.decision` `revoked` / `released` |
| Fixture (electrical) | `fixture_feedback_assert`, `fixture_feedback_deassert` — raw sense channel + threshold doc |

Redact secrets; no audio in attachments ([redaction.md](../contracts/redaction.md)).

### Grant / renew / release vs fixture feedback

| Observation | Allowed interpretation |
| --- | --- |
| `tx.decision` `granted` | May transmit per policy — **not** fixture assert, not RF |
| Accepted renew | Deadline = receipt + 1.0 s — **not** proof fixture stayed asserted |
| `tx.release` / `revoked` | Unkey intent — measure to commanded deassert; **separately** log fixture deassert |
| Fixture still asserted after commanded deassert + G0 allowance | Stuck-output class — fail if G0 says so; **not** “carrier stuck” |
| Renew after terminal TX | Policy violation if lease extends |

**Forbidden claims:** carrier-off, on-air, RF validation, or “transmission confirmed” derived from fixture feedback, GPIO, or COS routed through the same PTT driver.

## Fail-safe unkey timing

Structure aligns with [ptt-arbitration-contract.md](./ptt-arbitration-contract.md#authority-and-fail-safe). Campaign applies **G0 budget sheet**; this doc does not fix the final allowance number.

### Scenarios

| ID | Fault | Start marker (typical) | End markers |
| --- | --- | --- | --- |
| F1 | Lease TTL miss | Last valid renew acceptance | Commanded deassert; **record** `fixture_feedback_deassert` |
| F2 | Operator release | `tx.release` accepted | Same |
| F3 | WSS partition mid-TX | Transport loss at session layer | Same as F1 |
| F4 | Session heartbeat 2× miss | Second miss | Unkey + revoke if applicable |
| F5 | Hub crash | Hub SIGKILL | Core TTL unkey without Hub |
| F6 | Handset crash | Process death while granted | TTL unkey; no TX after relaunch without new hold |
| F7 | Touch cancel pre-grant | Cancel before `tx.decision` | Idle; no assert |
| F8 | Late grant after cancel | `granted` after cancel | Handset idle; no assert |

**Post-fault renew:** After F1/F3/F5/F6, no lease revival from queued renews; finger down does not resume without new `tx.request`.

### Trial record

| Field | Value |
| --- | --- |
| `trial_id` | |
| `budget_sheet_revision` | G0 id |
| `scenario_id` | |
| `fault_injection_mono` | |
| `lease_expiry_mono` | if applicable |
| `last_valid_renew_mono` | |
| `watchdog_deadline_mono` | |
| `commanded_deassert_mono` | |
| `fixture_feedback_deassert_mono` | measured only |
| `delta_commanded_ms` | per G0 |
| `delta_fixture_ms` | informational unless G0 gates on it |
| `pass` | per G0 rules |
| `notes` | fixture threshold, wiring sketch id |

## Weak-network matrix (mock Hub, no fixture required)

`LabInstrumentedSignalingTransport`: one-way latency, receive drop probability, send queue drops.

| Profile | `oneWayLatencyMs` | `receiveDropProbability` | `sendQueueDrops` | Intent |
| --- | ---: | ---: | ---: | --- |
| baseline | 0–5 | 0 | 0 | Control |
| laggy | 150 | 0 | 0 | Renew near TTL |
| lossy | 20 | 0.05 | 0 | F1 unkey |
| burst | 10 | 0 | 5 | Dropped renew sends |
| partition | n/a | 1.0 after grant | n/a | F3 |

Signed-device throttling (Wi‑Fi/cellular) is optional appendix — still G1 signaling-only unless fixture campaign is approved under G0.

## Fault injection catalog

Same as simulation plan in [ptt-arbitration-contract.md](./ptt-arbitration-contract.md#test-plan-simulation), plus bench injections: Hub crash, renew freshness violation, second client `tx.busy`, IdP session revoke.

Automated: `./scripts/check-arc-ptt.sh` (`PTTArbitration`). Fixture campaigns and results files are follow-on PRs after G0/G1 sign-off.

## Phased deliverables

| Item | Gate |
| --- | --- |
| This document | #581 docs PR |
| Signed budget sheet + fixture wiring record | G0, before capture |
| Trial CSV/JSON | G1 after capture |
| Energized-TX dummy load | G2 |
| On-air runbook | G3 after bench review |

## Rollback

Disconnect fixture; revert to mock-only Hub sessions. No change to autonomous repeater when ARC Command is absent.

## Related

- [ptt-arbitration-contract.md](./ptt-arbitration-contract.md)
- [arc-command-hub.md](../arc-command-hub.md)
- `MockArcCommandHub`, `SimulatedCorePTTArbiter`, `LabInstrumentedSignalingTransport`, `ArcPTTHoldController`
- ADR [0020](../adr/0020-arc-command-watch-session-ownership-and-transmit.md)
- [#530](https://github.com/gmisner/moreopenrepeater/issues/530), [#581](https://github.com/gmisner/moreopenrepeater/issues/581)