# ARC Command epic progress

Parent: [#521](https://github.com/gmisner/moreopenrepeater/issues/521). Normative
choices remain in [ADR 0017](../adr/0017-arc-command-mobile-clients.md) and follow-on ADRs.

**Last updated:** 2026-12-17 (lab / CI merge state; not release sign-off).

## Merged lab work (issues closed or docs spike)

| ID | Issue | Notes |
| --- | --- | --- |
| M01 | [#522](https://github.com/gmisner/moreopenrepeater/issues/522) | ADR 0017 accepted |
| M02 | [#523](https://github.com/gmisner/moreopenrepeater/issues/523) | Handset–Hub contracts |
| M03 | [#524](https://github.com/gmisner/moreopenrepeater/issues/524) | Shared Swift SDK |
| M04 | [#525](https://github.com/gmisner/moreopenrepeater/issues/525) | Auth and network profiles |
| M05 | [#526](https://github.com/gmisner/moreopenrepeater/issues/526) | UI design system |
| M06 | [#527](https://github.com/gmisner/moreopenrepeater/issues/527) | iPhone shell |
| M07 | [#528](https://github.com/gmisner/moreopenrepeater/issues/528) | iPad shell |
| M08 | [#529](https://github.com/gmisner/moreopenrepeater/issues/529) | RX audio engine |
| M09 | [#530](https://github.com/gmisner/moreopenrepeater/issues/530) | PTT arbitration **sim/lab** ([#570](https://github.com/gmisner/moreopenrepeater/issues/570) for device matrix) |
| M10 | [#531](https://github.com/gmisner/moreopenrepeater/issues/531) | Channel directory |
| M11 | [#532](https://github.com/gmisner/moreopenrepeater/issues/532) | Multi-monitor / scan |
| M12 | [#533](https://github.com/gmisner/moreopenrepeater/issues/533) | **Feasibility + runbook docs merged**; on-device Bluetooth matrix still open |
| M13 | [#534](https://github.com/gmisner/moreopenrepeater/issues/534) | Workspaces |
| M14 | [#535](https://github.com/gmisner/moreopenrepeater/issues/535) | Activity / history |
| M15 | [#536](https://github.com/gmisner/moreopenrepeater/issues/536) | Topology / map |
| M16 | [#537](https://github.com/gmisner/moreopenrepeater/issues/537) | Diagnostics |
| M18 | [#539](https://github.com/gmisner/moreopenrepeater/issues/539) | Watch **read-only** spike ([#578](https://github.com/gmisner/moreopenrepeater/issues/578)); Watch TX [#576](https://github.com/gmisner/moreopenrepeater/issues/576) |

## Still open (release / hardware gates)

| ID | Issue | Blocker |
| --- | --- | --- |
| M12 | [#533](https://github.com/gmisner/moreopenrepeater/issues/533) | Physical background audio + Bluetooth verification |
| M17 | [#538](https://github.com/gmisner/moreopenrepeater/issues/538) | External PTT accessory device matrix |
| M19 | [#540](https://github.com/gmisner/moreopenrepeater/issues/540) | Accessibility + UI test harness |
| M20 | [#541](https://github.com/gmisner/moreopenrepeater/issues/541) | TestFlight / release readiness |

Epic acceptance criteria on #521 stay unchecked until live RF bench, weak-network
tests, maintainer release approval, and the gates above are satisfied.