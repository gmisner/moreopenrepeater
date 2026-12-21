# ARC Command epic progress

Parent: [#521](https://github.com/gmisner/moreopenrepeater/issues/521). Normative
choices remain in [ADR 0017](../adr/0017-arc-command-mobile-clients.md) and follow-on ADRs.

**Last updated:** 2026-12-17 (Hub lab WSS #593 merged; not release sign-off).

## Merged lab work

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
| M09 | [#530](https://github.com/gmisner/moreopenrepeater/issues/530) | PTT arbitration **sim/lab**; RF-free bench plan [#581](https://github.com/gmisner/moreopenrepeater/issues/581)/[#585](https://github.com/gmisner/moreopenrepeater/pull/585) |
| M10 | [#531](https://github.com/gmisner/moreopenrepeater/issues/531) | Channel directory |
| M11 | [#532](https://github.com/gmisner/moreopenrepeater/issues/532) | Multi-monitor / scan |
| M12 | [#533](https://github.com/gmisner/moreopenrepeater/issues/533) | Feasibility + runbook docs merged; **on-device matrix still open** |
| M13 | [#534](https://github.com/gmisner/moreopenrepeater/issues/534) | Workspaces |
| M14 | [#535](https://github.com/gmisner/moreopenrepeater/issues/535) | Activity / history |
| M15 | [#536](https://github.com/gmisner/moreopenrepeater/issues/536) | Topology / map; `topology.snapshot` companion [#568](https://github.com/gmisner/moreopenrepeater/pull/568) |
| M16 | [#537](https://github.com/gmisner/moreopenrepeater/issues/537) | Diagnostics |
| M17 | [#538](https://github.com/gmisner/moreopenrepeater/issues/538) | Lab/mock accessory bridge [#586](https://github.com/gmisner/moreopenrepeater/pull/586); **signed-device matrix still open** |
| M18 | [#539](https://github.com/gmisner/moreopenrepeater/issues/539) | Watch read-only [#578](https://github.com/gmisner/moreopenrepeater/pull/578); ADR 0020 **Accepted** [#583](https://github.com/gmisner/moreopenrepeater/pull/583); HTTPS read [#589](https://github.com/gmisner/moreopenrepeater/pull/589); mock PTT [#587](https://github.com/gmisner/moreopenrepeater/pull/587) |
| M19 | [#540](https://github.com/gmisner/moreopenrepeater/issues/540) | Lab a11y harness [#588](https://github.com/gmisner/moreopenrepeater/pull/588); Simulator/device VoiceOver still manual |
| M20 | [#541](https://github.com/gmisner/moreopenrepeater/issues/541) | TestFlight readiness docs [#584](https://github.com/gmisner/moreopenrepeater/pull/584); physical upload remains maintainer |
| M21 | [#543](https://github.com/gmisner/moreopenrepeater/issues/543) | Hub sidecar scaffold [#546](https://github.com/gmisner/moreopenrepeater/pull/546) |
| M21.2 | [#591](https://github.com/gmisner/moreopenrepeater/issues/591) | Lab WSS signaling adapter [#593](https://github.com/gmisner/moreopenrepeater/pull/593) |

Also landed: epic STATUS doc [#582](https://github.com/gmisner/moreopenrepeater/pull/582); handshake media-negotiate flake harden [#590](https://github.com/gmisner/moreopenrepeater/pull/590); STATUS refresh [#592](https://github.com/gmisner/moreopenrepeater/pull/592).

## Next lab slices (software; no RF)

| Slice | Issue |
| --- | --- |
| STATUS after #593 | [#596](https://github.com/gmisner/moreopenrepeater/issues/596) |
| ClientSDK lab WSS transport | [#597](https://github.com/gmisner/moreopenrepeater/issues/597) |
| LabHost against Hub WSS | [#598](https://github.com/gmisner/moreopenrepeater/issues/598) |
| Hub presence over WSS | [#599](https://github.com/gmisner/moreopenrepeater/issues/599) |
| SDK heartbeat vs lab Hub | [#600](https://github.com/gmisner/moreopenrepeater/issues/600) |
| SDK PTT sim over Hub socket | [#601](https://github.com/gmisner/moreopenrepeater/issues/601) |
| Hub `media.negotiate` stub | [#602](https://github.com/gmisner/moreopenrepeater/issues/602) |
| Hub HTTPS lab discovery | [#603](https://github.com/gmisner/moreopenrepeater/issues/603) |
| Mock site-session freshness | [#604](https://github.com/gmisner/moreopenrepeater/issues/604) |
| Two-client isolation / revoke | [#605](https://github.com/gmisner/moreopenrepeater/issues/605) |

## Still open (owner / hardware / release gates)

| Gate | Issue / note |
| --- | --- |
| Background audio + Bluetooth on device | [#533](https://github.com/gmisner/moreopenrepeater/issues/533) D1–D10 LabHost matrix |
| External PTT accessory on signed iPhone | [#538](https://github.com/gmisner/moreopenrepeater/issues/538) device matrix (lab mock already merged) |
| RF-free fixture capture (G0) then G2/G3 | [#581](https://github.com/gmisner/moreopenrepeater/issues/581) plan on main; G2/G3 need separate GearBox approval |
| Live RF / weak-network / release sign-off | Epic acceptance on #521 — unchecked |

Epic acceptance criteria on #521 stay unchecked until live RF bench, weak-network
tests, maintainer release approval, and the device gates above are satisfied.
