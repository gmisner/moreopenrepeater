# Arc two-site bench

Status: **landed lab harness** under
[#393](https://github.com/gmisner/moreopenrepeater/issues/393). Script:
`spikes/arc_two_site_bench.py`. Conformance case ARC-C-016 —
[arc-conformance-v1.md](arc-conformance-v1.md).

## Results (2026-12-06, localhost)

```text
PYTHONPATH=src .venv/bin/python spikes/arc_two_site_bench.py --pattern xx  → ok
PYTHONPATH=src .venv/bin/python spikes/arc_two_site_bench.py --pattern ik  → ok
```

Shared handshake hash matched on both sides; presence and TG join crossed the
signal plane. Tailscale host `moreopenrepeater` (100.122.199.92) answered the
dashboard but `/api/arc` was **404** (install predates Arc module) — use it as
a second site after upgrade, not for this bench.

## Goal

Prove two `ArcUdpTransport` peers on **localhost** complete:

1. Noise handshake (XX baseline; IK when peer static configured)
2. Session ready
3. `presence.announce` over the signal plane

No RF, no GPIO, no production default. Exit code **0** on success; non-zero on
handshake / presence failure.

## How to run (localhost)

From the repo root (API / contracts importable on `PYTHONPATH` as other spikes):

```bash
python spikes/arc_two_site_bench.py
```

Expected shape (exact flags may match the script’s `--help` once landed):

- Two UDP ports on `127.0.0.1`
- Ephemeral or fixture site keys
- Print local/peer **fingerprints** (hex only — no raw private keys)
- Emit/receive `presence.announce`
- Exit 0

Optional verbose:

```bash
python spikes/arc_two_site_bench.py -v
```

CI / conformance:

```bash
pytest tests/contracts/test_arc_conformance_v1.py -q -k ARC-C-016
# or invoke the spike from that test
```

## What success means

| Check | Pass |
| --- | --- |
| Both transports bind | No `address already in use` |
| Noise finishes | Session ready on both sides |
| Presence | At least one `presence.announce` observed remote |
| Safety | Process does not touch PTT/GPIO; no core required |

Failure modes to keep honest: wrong pin, port blocked, missing `noiseprotocol`,
mismatched pattern (XX vs IK).

## Optional second site: Tailscale MOR host

When auth to the lab host is available, a second physical/VM site can replace
one localhost peer:

| Host | Role |
| --- | --- |
| Local laptop / CI | Peer A — `spikes/arc_remote_peer_bench.py` (no radio Docker devices needed) |
| Tailscale host **`moreopenrepeater`** | Peer B — API Arc module + UDP publish |

### Bind / publish requirements

Arc UDP now binds **`0.0.0.0`** (was loopback-only, which blocked Tailscale).
On Docker installs, publish the listen port with the optional override:

```bash
# on moreopenrepeater
cd docker
docker compose -f compose.yaml -f compose.arc-udp.yaml up -d api
# then enable Arc via dashboard/API: listen 4497, peer = laptop Tailscale IP
```

Laptop side (initiator, XX):

```bash
PYTHONPATH=src .venv/bin/python spikes/arc_remote_peer_bench.py \
  --listen 4497 --peer 100.122.199.92 --peer-port 4497 \
  --site-id 1 --peer-site-id 2 --initiator
```

Full local **Docker** as peer A needs host sound/PTT devices (core devices);
on a Mac without those, use the spike above instead of `compose up`.

**Proven (2026-12-06):** laptop spike ↔ MOR host-network spike over Tailscale
UDP 4499 completed Noise XX (shared handshake hash). API-container Arc on
published UDP also works after responder accepts Docker-SNAT'd sources
(replies still use the configured Tailscale peer address).

Notes:

- Use Tailscale IPs / MagicDNS names in `arc_peer_host` — still **IP Arc**, not
  OTA encryption ([#220](https://github.com/gmisner/moreopenrepeater/issues/220))
- Prefer pinned pubkeys; confirm fingerprints out-of-band
- Keep `arc_enabled` scoped to the bench; GMRS refuse still applies on real
  installs
- This path is **optional** and operator-auth dependent — not required for
  ARC-C-016 (localhost is enough)

Do not treat a Tailscale success as production mesh certification.

## Non-goals

- Concurrent N-peer sessions / talkgroup fanout at scale (peer table landed; primary dials)
- OpenArc CA issuance
- Gateway extract (AllStar) — separate track
- Claiming OpenArc Certified

## Cross-links

- Transport: `api.arc_transport.ArcUdpTransport`
- Threat model: [arc-threat-model.md](arc-threat-model.md)
- Contracts: [arc.md](../contracts/arc.md)
