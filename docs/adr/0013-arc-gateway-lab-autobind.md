# ADR 0013: Arc gateway USRP lab auto-bind from config

Status: **accepted** (2026-12-10, issue #393, extends ADR 0012).
Maintainer requested backlog item 7 after dedicated LinkAudio (#482/#483).

## Context

Arc↔AllStar/DMR/EchoLink gateways already auto-attach dedicated mixer slots when
`arc_*_gateway_enabled` is on. Lab UDP faces still required an explicit
`start_lab(...)` call. Operators need config-driven localhost lab bind without
colliding with production AllStar (`34001`) / DMR (`34011`) USRP ports.

## Decisions

1. **Config endpoints, default empty.** Per gateway:
   - `arc_<gw>_lab_usrp_listen` (`host:port`, optional; default ephemeral
     `127.0.0.1:0` when empty)
   - `arc_<gw>_lab_usrp_node` (required to bind)
   - `arc_<gw>_lab_arc_peer` (required to bind)
2. **Enable alone does not open sockets.** Lab starts only when `wanted()` and
   both node + arc_peer parse as `host:port`. Clearing endpoints or disabling
   stops the lab (path death / unkey).
3. **Reconcile from the Arc lifecycle loop** (`reconcile_gateway_labs`) —
   idempotent on the binding key; GMRS refuse skips; no GPIO/PTT ownership.
4. **Stay off production USRP ports.** Document suggested lab ports
   (`34101`/`32101` AllStar, `34111`/`32111` DMR, `34121`/`32121` EchoLink);
   do not auto-fill them.

## Consequences

- `ArcModule.reconcile_gateway_labs` + Optional bridges TextInputs.
- Classic `AllStarAudio` / `DmrAudio` env paths unchanged.
- Radio safety unchanged: local TOT/ID/PTT stay in the core.

## Non-goals

- Auto-starting production ASL/DVSwitch bridges from Arc config
- Shipping any lab bound by default
- Claiming live RF validation from lab UDP alone
