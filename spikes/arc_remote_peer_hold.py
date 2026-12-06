"""Hold an Arc UDP peer and print KEYUP/media stats (#393 lab).

Unlike arc_remote_peer_bench.py (exits after handshake), this stays up so you
can key the far site and watch KEYUP/media counters. No RF / GPIO / PTT.

  PYTHONPATH=src .venv/bin/python spikes/arc_remote_peer_hold.py \\
    --listen 4497 --peer 100.122.199.92 --peer-port 4497 \\
    --site-id 1 --peer-site-id 2 --initiator
"""
from __future__ import annotations

import argparse
import asyncio
import signal
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from api.arc_noise import generate_site_key  # noqa: E402
from api.arc_peer import ArcPeerSession  # noqa: E402
from api.arc_transport import ArcUdpTransport  # noqa: E402


class _Sink:
    def __init__(self) -> None:
        self.keyup = 0
        self.end = 0
        self.media = 0
        self.last = ""

    def handle_link_event(self, event: object) -> None:
        self.last = type(event).__name__


async def _run(args: argparse.Namespace) -> int:
    sink = _Sink()
    key = generate_site_key()
    peer = ArcPeerSession(sink)
    peer.configure_identity(args.site_id)
    peer.configure_presence(True)

    # Count after decrypt/parse inside handle_datagram (Noise AEAD ends there).
    original = peer.handle_datagram

    def counted(data: bytes, source: tuple[str, int]):
        was_keyed = peer.keyed
        packet = original(data, source)
        if packet is not None:
            sink.media += 1
            if packet.keyup and not was_keyed:
                sink.keyup += 1
            if packet.end or (was_keyed and not peer.keyed):
                sink.end += 1
        return packet

    peer.handle_datagram = counted  # type: ignore[method-assign]

    transport = ArcUdpTransport(
        peer,
        listen_host=args.listen_host,
        listen_port=args.listen,
        peer_host=args.peer,
        peer_port=args.peer_port,
        initiator=args.initiator,
        local_site_id=args.site_id,
        peer_site_id=args.peer_site_id,
        noise_pattern="xx",
        local_static_key=key,
    )
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:
            pass

    await transport.start()
    print(
        f"holding peer listen={args.listen_host}:{args.listen} "
        f"peer={args.peer}:{args.peer_port} initiator={args.initiator}",
        flush=True,
    )
    deadline = loop.time() + args.timeout
    while loop.time() < deadline and not transport._handshake_complete:
        await asyncio.sleep(0.05)
    if not transport._handshake_complete:
        print("handshake timeout", file=sys.stderr)
        await transport.stop()
        return 1
    print(
        f"handshake ok ready={peer.session_ready} linked={peer.linked} "
        f"hash={transport.status().get('handshake_hash')}",
        flush=True,
    )
    print("waiting for KEYUP/media (Ctrl-C to stop)…", flush=True)
    last_report = 0.0
    while not stop.is_set():
        await asyncio.sleep(0.25)
        now = time.monotonic()
        if now - last_report >= 2.0 and (sink.media or sink.keyup):
            print(
                f"media={sink.media} keyup={sink.keyup} end={sink.end} "
                f"peer_keyed={peer.keyed} link_event={sink.last or '—'}",
                flush=True,
            )
            last_report = now
    await transport.stop()
    print(
        f"stopped media={sink.media} keyup={sink.keyup} end={sink.end}",
        flush=True,
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--listen-host", default="0.0.0.0")
    parser.add_argument("--listen", type=int, default=4497)
    parser.add_argument("--peer", required=True)
    parser.add_argument("--peer-port", type=int, default=4497)
    parser.add_argument("--site-id", type=int, default=1)
    parser.add_argument("--peer-site-id", type=int, default=2)
    parser.add_argument("--initiator", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--timeout", type=float, default=20.0, help="Handshake timeout seconds")
    return asyncio.run(_run(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
