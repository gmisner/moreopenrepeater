# Hub–core PTT arbitration contract (single-site, simulation slice)

Status: **lab draft** — ARC-M09 ([#530](https://github.com/gmisner/moreopenrepeater/issues/530)),
parent epic [#521](https://github.com/gmisner/moreopenrepeater/issues/521) / architecture [#221](https://github.com/gmisner/moreopenrepeater/issues/221).

**GearBox approval:** SINGLE-SITE, SIMULATION-ONLY. No changes to `src/`, `core/`, GPIO,
audio paths, or live RF. Normative wire shapes remain ADR [0018](../adr/0018-arc-command-handset-hub-protocol.md)
and [arc-command-client.md](../contracts/arc-command-client.md).

## Authority and fail-safe

| Role | May do | Must not do |
| --- | --- | --- |
| **Core** | Grant/deny/revoke PTT; enforce TOT/ID/GMRS; issue active TX lease TTL; unkey on lease loss, revoke, session loss, or crash | Delegate RF authority to Hub, dashboard, or handset |
| **ARC Command Hub** | Authenticate operator; forward `tx.request` / `tx.lease.renew` / `tx.release`; screen freshness/replay/idempotency; emit `tx.decision` | Assert GPIO; prove RF from control messages; block core real-time paths |
| **Handset (SDK/UI)** | Hold-to-talk **intent**; renew on cadence while granted; release on unkey; show **granted** only after `tx.decision` grant | Resume TX after lease expiry without a **new** grant; auto-TX after reconnect |

**Fail-safe unkey:** On active TX lease expiry without timely renew, session revoke,
transport loss, operator release, or core revocation, the site must **unkey** (core-owned).
Handset UI returns to non-transmitting state; **no** implicit re-grant while the finger
remains down after expiry.

**Grant ownership:** `session_boot_id` identifies a client ordering epoch only — it must
**never** own a transmit grant. Mock grants bind to a Hub-issued session identity
(`lease_token` + `session_affinity_id`). Production ownership binds verified principal
(issuer + subject), authenticated Hub/session generation, site/channel, and `grant_id`;
session affinity does **not** carry TX across reconnect.

**Lease-loss budget (bench — numeric margin TBD for pre-bench approval):** last valid core
acceptance to RF off ≤ **1.0 s** plus a **fixed pre-approved allowance** for control
scheduling, deassertion, RF tail, and measurement uncertainty. Measure separately:
fault-to-RF-off, release-to-RF-off, and post-fault queued renewal behavior. Record:
shared-timebase fault marker / last accepted sequence, watchdog deadline, commanded vs
applied PTT and independent carrier transition (with grant/session correlation), detector
threshold and uncertainty, rig/build/config/load, trial count, p95/max, and every failed
trace. Distinguish local preemption from a stuck remote grant.

**Worst-case unkey timing budget (lab targets, bench required later):**

| Event | Lab simulation target | Bench evidence (out of scope here) |
| --- | --- | --- |
| Lease TTL miss (no valid renew) | ≤ **1.0s** after last valid core acceptance + fixed allowance (see above) | Independent **carrier-detect** or monitored receiver keyed/not-keyed trace correlated with `tx.decision` / `tx.ended` |
| WSS drop mid-TX | Unkey begins at core on session/lease watchdog; handset idle ≤ TTL | Packet capture + RF carrier drop timeline |
| Hub crash | Core TTL expiry unkeys | Supervisor restart + RF trace |
| Handset crash | Core TTL expiry unkeys; **no** TX resume on app restart without new hold | Crash injection + RF trace |

GPIO write events are **never** proof of on-air transmission ([#221](../AGENTS.md)).

## Scope: simulated vs physical

| Behavior | This slice (Swift mock + contract) | Physical bench (future) |
| --- | --- | --- |
| Message shapes, screening, idempotency | `SimulatedCorePTTArbiter`, `MockArcCommandHub`, SDK tests | N/A |
| Hold-to-talk UX, lease renew cadence | `ArcPTTHoldController`, Operator/iPad shells | Human factors |
| External PTT accessory ingress (lab) | `ArcExternalPTTHoldBridge` + `accessory.ptt.lab` capability, [external-ptt-accessory-lab.md](external-ptt-accessory-lab.md) | Signed iPhone + HID/BLE bench ([#538](https://github.com/gmisner/moreopenrepeater/issues/538)) |
| RF unkey latency under load | Time-modeled in tests only | [ptt-isolated-bench-plan.md](./ptt-isolated-bench-plan.md) ([#581](https://github.com/gmisner/moreopenrepeater/issues/581)); RF-free mock Hub + PTT fixture electrical feedback; budgets pre-agreed; no RF/carrier claims from fixture |
| Multi-site / cross-hub arbitration | **Out of scope** | ADR 0018 multi-hub rules |

## Arbitration domain (single-site)

One **RF arbitration domain** per `site_id`. At most **one** active TX grant per domain
(core). Channel / talkgroup is carried on `tx.request.channel_id` (explicit destination);
the core binds grant to that destination and rejects grants when destination freshness
denies TX (unknown / stale / offline).

## Wire messages (ADR 0018 v0.1)

Client → Hub (signaling):

| `kind` | Purpose |
| --- | --- |
| `tx.request` | Hold intent; `channel_id`, `idempotency_key`, `wire_nonce`, session `lease_token` |
| `tx.lease.renew` | Extend active lease; `grant_id`, session `lease_token` |
| `tx.release` | Operator unkey; `grant_id` |

Hub → Client:

| `kind` | Purpose |
| --- | --- |
| `tx.decision` | `status`: `granted` \| `denied` \| `duplicate` \| `expired` \| `released` \| `revoked` |

**Deferred (Architect — separate capability-negotiated revision):** production
`tx.lease.ack` Hub→client is **not** in v0.1 schema. **This lab slice** exercises confirmed
renewals only through the typed in-process seam `ArcLabLeaseRenewalConfirming` on the mock Hub
(never via the shared codec or signaling transport). A renewal acceptance must correlate with the accepted renew request,
active `grant_id`, and authenticated session; carry bounded validity; never revive a terminal
hold; and represent **lease state**, not RF evidence. Do **not** infer acceptance from
sending a renew, the initial `tx.decision`, or a UTC deadline alone. TTL resets to
**accepted-receipt time + 1.0 s** (not `+= 1s` on the prior expiry). **250 ms** is send
cadence only.

## Active TX lease (lab values)

| Parameter | Value | Notes |
| --- | --- | --- |
| TTL (`tx_lease_initial_s` / post-renew) | **1.0 s** | On grant and each accepted renew: **receipt time + 1.0 s** |
| Client renew cadence (`tx_lease_renewal_s`) | **0.25 s** | Sender cadence only, not TTL |
| Renew sender freshness (`tx_lease_renew_sender_freshness_s`) | **0.05 s** | Mock/lab: reject when send-to-acceptance age (hub receipt − `header.emitted_at`) is **below zero** (future-dated) or **above** this bound; rejected frames must not consume seq/idempotency or change lease deadlines |
| Session lease | 300 s wall, 2 s heartbeat, 2 misses → revoke | ADR 0018 |

After expiry without renew: core **revokes** grant (simulation emits `tx.decision` `revoked`
or implicit unkey); handset **must not** auto-renew or auto-request until operator releases
and starts a **fresh** hold.

## State machine (core arbitration — simulation)

```text
                    tx.request (valid)
         ┌──────────────────────────────────┐
         │                                  ▼
      IDLE ── busy / deny ─────────────► DENIED (terminal until new request)
         ▲                                  │
         │         tx.release               │
         │    ┌─────────────────────────────┘
         │    │
    GRANTED ◄──┘
         │  renew (valid, before TTL)
         ├──► GRANTED (TTL = renew receipt + 1s)
         │  TTL expiry / revoke / session loss
         └──► UNKEYED (idle at core; tx.decision revoked|released)
```

**Handset hold-to-talk (SDK):** `idle` → `requesting` on touch down → `granted` only on
`tx.decision.granted` → `idle` on release, deny, revoke, expiry, or disconnect. Touch
**cancel** before grant → `cancelPTTRequest` → `idle` (no grant).

## Stale, duplicate, and ordering

| Mechanism | Rule |
| --- | --- |
| **Idempotency** | Same `idempotency_key` before `deadline` → `tx.decision` `duplicate` (no second grant) |
| **`wire_nonce`** | Replay guard — reuse → `denied` `tx.replay_rejected` |
| **Monotonic `header.seq`** | Scoped to the **authenticated Hub session epoch** (verified session lease + affinity — not `boot_id` alone). Stale or duplicate `header.seq` → `tx.decision` `status: denied`, `error.code: tx.sequence_stale` (not a separate `tx.denied` message kind). Terminal TX state is fenced before side effects; duplicates after a terminal decision follow idempotency precedence in [arc-command-client.md](../contracts/arc-command-client.md). |
| **Stale request** | `deadline` passed → `expired` |

## Busy / contention (single-site)

When domain already **GRANTED** to another operator session:

- Second `tx.request` → `denied`, code **`tx.busy`**, `retryable: true`
- No preemption by hold duration in v1 lab policy (voice priority / net control is core policy, not in this slice)

## Revocation

Core (or lab `SimulatedCorePTTArbiter.revokeActiveGrant`) may emit `tx.decision` with
`status: revoked` at any time during GRANTED. Handset stops renewals, clears granted UI,
does not re-request until new operator hold.

## Test plan (simulation)

Automated (Swift Testing, `scripts/check-arc-ptt.sh`):

1. Touch cancel before grant — remains idle, no grant.
2. App disconnect / reconnect — PTT idle; no restored grant ([#530](https://github.com/gmisner/moreopenrepeater/issues/530)).
3. Connection loss during grant — coordinator disconnect clears TX state.
4. Duplicate `idempotency_key` — duplicate decision, single grant.
5. Replay `wire_nonce` — denied.
6. Revocation mid-TX — idle, no renew.
7. Lease expiry without renew — idle; hold finger **does not** auto-resume TX.
8. Two clients, one site — second request `tx.busy`.
9. Deny paths — stale destination, invalid session lease, site scope.
10. **Late grant after touch cancel** — remains idle; orphan `tx.release` when Hub reachable.
11. **Two successive holds** in one session — strictly increasing `header.seq`; no `tx.sequence_stale`.
12. **Sustained hold** past first TTL with renew pump — lab renew acks keep grant alive.
13. **Reconnect** — stale `tx.decision` after cancel ignored; TX not restored.

Manual (optional): Operator Shell / iPad Dispatch lab session hold-to-talk against Mock Hub.

## Related

- [ptt-isolated-bench-plan.md](./ptt-isolated-bench-plan.md) — RF-free mock Hub + isolated PTT fixture, electrical feedback, G0 budgets, unkey timing ([#581](https://github.com/gmisner/moreopenrepeater/issues/581))
- ADR [0017](../adr/0017-arc-command-mobile-clients.md), [0018](../adr/0018-arc-command-handset-hub-protocol.md), [0019](../adr/0019-arc-command-authentication-and-network-profiles.md)
- `apps/ArcCommand/ClientSDK` — `SimulatedCorePTTArbiter`, `ArcPTTHoldController`, `ArcExternalPTTHoldBridge` (#538 lab)
- Python conformance: `tests/contracts/test_arc_command_client.py` (unchanged in this slice)