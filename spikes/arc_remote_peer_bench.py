#!/usr/bin/env python3
"""One-sided Arc peer for a remote second site (#393).

Use this on a laptop (no radio Docker devices) against Tailscale MOR, or
any host that already runs ArcUdpTransport / the API Arc module.

  # Local initiator → remote responder
  PYTHONPATH=src .venv/bin/python spikes/arc_remote_peer_bench.py \\
    --listen 4497 --peer 100.122.199.92 --peer-port 4497 \\
    --site-id 1 --peer-site-id 2 --initiator

No RF / GPIO / PTT. Exit 0 when Noise completes (and optional presence).
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from api.arc_noise import generate_site_key, public_key_bytes  # noqa: E402
from api.arc_peer import ArcPeerSession  # noqa: E402
from api.arc_transport import ArcUdpTransport  # noqa: E402


class _Sink:
    def handle_link_event(self, event: object) -> None:
        return None


async def _run(args: argparse.Namespace) -> dict:
    key = generate_site_key()
    peer = ArcPeerSession(_Sink())
    peer.configure_identity(args.site_id, talkgroup_id=args.talkgroup_id)
    peer.configure_presence(True)

    peer_pub = None
    if args.pattern == "ik":
        if not args.peer_static_pubkey:
            raise SystemExit("--peer-static-pubkey required for Noise IK")
        peer_pub = args.peer_static_pubkey

    transport = ArcUdpTransport(
        peer,
        listen_host=args.listen_host,
        listen_port=args.listen,
        peer_host=args.peer,
        peer_port=args.peer_port,
        initiator=args.initiator,
        local_site_id=args.site_id,
        peer_site_id=args.peer_site_id,
        noise_pattern=args.pattern,
        local_static_key=key if args.pattern == "ik" else (args.site_static_key or key),
        peer_static_pubkey=peer_pub,
    )
    await transport.start()
    try:
        deadline = asyncio.get_running_loop().time() + args.timeout
        while asyncio.get_running_loop().time() < deadline:
            if transport._handshake_complete:
                break
            await asyncio.sleep(0.05)
        if not transport._handshake_complete:
            raise TimeoutError(
                f"handshake did not complete with {args.peer}:{args.peer_port} "
                f"(listen {args.listen_host}:{args.listen})"
            )
        for _ in range(10):
            await asyncio.sleep(0.05)
        return {
            "transport": transport.status(),
            "peer": peer.status(),
            "local_static_pubkey": public_key_bytes(key).hex(),
        }
    finally:
        await transport.stop()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--listen-host", default="0.0.0.0")
    parser.add_argument("--listen", type=int, default=4497)
    parser.add_argument("--peer", required=True, help="Remote peer host / Tailscale IP")
    parser.add_argument("--peer-port", type=int, default=4497)
    parser.add_argument("--site-id", type=int, default=1)
    parser.add_argument("--peer-site-id", type=int, default=2)
    parser.add_argument("--talkgroup-id", type=int, default=0)
    parser.add_argument("--initiator", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--pattern", choices=("xx", "ik"), default="xx")
    parser.add_argument("--site-static-key", default="")
    parser.add_argument("--peer-static-pubkey", default="")
    parser.add_argument("--timeout", type=float, default=15.0)
    args = parser.parse_args()
    try:
        result = asyncio.run(_run(args))
    except TimeoutError as error:
        print(f"arc_remote_peer_bench fail: {error}", file=sys.stderr)
        return 1
    print("arc_remote_peer_bench ok")
    print(f"  pattern={args.pattern} listen={args.listen_host}:{args.listen}")
    print(f"  peer={args.peer}:{args.peer_port}")
    tr = result["transport"]
    print(f"  handshake={tr.get('handshake_complete')} hash={tr.get('handshake_hash')}")
    print(f"  local_fp={tr.get('local_fingerprint')} peer_pin_fp={tr.get('peer_pin_fingerprint')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
