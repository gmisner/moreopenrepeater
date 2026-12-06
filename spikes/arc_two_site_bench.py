#!/usr/bin/env python3
"""Two-site Arc UDP bench on localhost (#393).

Runs two ArcUdpTransport peers (Noise XX or IK), waits for handshake, drains
presence/talkgroup signaling, then exits 0. No RF / GPIO / PTT.

  PYTHONPATH=src .venv/bin/python spikes/arc_two_site_bench.py
  PYTHONPATH=src .venv/bin/python spikes/arc_two_site_bench.py --pattern ik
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


async def _run(*, pattern: str, timeout: float) -> dict:
    key_a = generate_site_key()
    key_b = generate_site_key()
    pub_a = public_key_bytes(key_a)
    pub_b = public_key_bytes(key_b)

    peer_a = ArcPeerSession(_Sink())
    peer_b = ArcPeerSession(_Sink())
    peer_a.configure_identity(1, talkgroup_id=42)
    peer_b.configure_identity(2, talkgroup_id=42)
    peer_a.configure_presence(True)
    peer_b.configure_presence(True)

    a = ArcUdpTransport(
        peer_a,
        listen_host="127.0.0.1",
        listen_port=45901,
        peer_host="127.0.0.1",
        peer_port=45902,
        initiator=True,
        local_site_id=1,
        peer_site_id=2,
        noise_pattern=pattern,
        local_static_key=key_a,
        peer_static_pubkey=pub_b if pattern == "ik" else None,
    )
    b = ArcUdpTransport(
        peer_b,
        listen_host="127.0.0.1",
        listen_port=45902,
        peer_host="127.0.0.1",
        peer_port=45901,
        initiator=False,
        local_site_id=2,
        peer_site_id=1,
        noise_pattern=pattern,
        local_static_key=key_b,
        peer_static_pubkey=pub_a if pattern == "ik" else None,
    )

    await a.start()
    await b.start()
    try:
        deadline = asyncio.get_running_loop().time() + timeout
        while asyncio.get_running_loop().time() < deadline:
            if a._handshake_complete and b._handshake_complete:
                break
            await asyncio.sleep(0.05)
        if not (a._handshake_complete and b._handshake_complete):
            raise TimeoutError("handshake did not complete")

        # Let signaling drain a few frames.
        for _ in range(10):
            await asyncio.sleep(0.02)

        return {
            "pattern": pattern,
            "a": a.status(),
            "b": b.status(),
            "peer_a": peer_a.status(),
            "peer_b": peer_b.status(),
        }
    finally:
        await a.stop()
        await b.stop()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pattern", choices=("xx", "ik"), default="xx")
    parser.add_argument("--timeout", type=float, default=5.0)
    args = parser.parse_args()
    result = asyncio.run(_run(pattern=args.pattern, timeout=args.timeout))
    print("arc_two_site_bench ok")
    print(f"  pattern={result['pattern']}")
    print(f"  a.fp={result['a'].get('local_fingerprint')} hash={result['a'].get('handshake_hash')}")
    print(f"  b.fp={result['b'].get('local_fingerprint')} hash={result['b'].get('handshake_hash')}")
    print(f"  a.presence_queued_or_remote={result['peer_b'].get('last_remote_presence') is not None}")
    print(f"  b.joined_tg={result['peer_b'].get('joined_talkgroup_id')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
