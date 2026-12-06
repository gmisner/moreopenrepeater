"""ArcModule dials every enabled arc_peers row (#393)."""
from __future__ import annotations

import asyncio

import pytest

pytest.importorskip("noise")

from api.arc_hub import ArcHubPeerSpec, ArcUdpHub
from api.arc_module import ArcModule
from api.arc_peer import ArcPeerSession
from controller.config import RepeaterConfig
from controller.config.facets.arc import ArcPeerPin


class _Sink:
    def __init__(self) -> None:
        self.events: list = []

    def handle_link_event(self, event) -> None:
        self.events.append(event)


def test_dialable_peers_skips_disabled():
    cfg = RepeaterConfig(
        arc_enabled=True,
        arc_listen_port=4497,
        arc_peers=[
            ArcPeerPin(host="10.0.0.1", port=4497, label="a", enabled=True),
            ArcPeerPin(host="10.0.0.2", port=4497, label="b", enabled=False),
            ArcPeerPin(host="10.0.0.3", port=4498, label="c", enabled=True),
        ],
    )
    mod = ArcModule(lambda: cfg, service=_Sink())
    dialable = mod.dialable_peers()
    assert [p.label for p in dialable] == ["a", "c"]
    assert mod.transport_wanted() is True


def test_status_marks_each_dialable_peer():
    cfg = RepeaterConfig(
        arc_enabled=True,
        arc_listen_port=4497,
        arc_peers=[
            ArcPeerPin(host="10.0.0.1", port=4497, label="a", enabled=True),
            ArcPeerPin(host="10.0.0.2", port=4498, label="b", enabled=True),
        ],
    )
    mod = ArcModule(lambda: cfg, service=_Sink())
    mod.start()
    mod.mark_session_ready(True)
    status = mod.status()
    assert status["ready_peers"] == 2
    assert status["link_state"] == "up"
    ready = [row for row in status["peers"] if row.get("session_ready")]
    assert len(ready) == 2
    assert sum(1 for row in status["peers"] if row.get("primary")) == 1


def test_start_preserves_ready_sessions_when_peer_keys_unchanged():
    """Reconcile loop calls start() every ~2s; must not orphan hub sessions (#393)."""
    cfg = RepeaterConfig(
        arc_enabled=True,
        arc_listen_port=4497,
        arc_peers=[
            ArcPeerPin(host="10.0.0.1", port=4497, label="a", enabled=True),
            ArcPeerPin(host="10.0.0.2", port=4498, label="b", enabled=True),
        ],
    )
    mod = ArcModule(lambda: cfg, service=_Sink())
    mod.start()
    first = list(mod._sessions)
    for session in first:
        session.mark_session_ready(True)
    assert mod.status()["ready_peers"] == 2
    mod.start()
    mod.start()
    assert mod._sessions == first
    assert mod.status()["ready_peers"] == 2
    assert all(session.session_ready for session in mod._sessions)


def test_module_hub_handshakes_two_peers():
    async def scenario():
        port_mod, port_a, port_b = 46311, 46312, 46313
        cfg = RepeaterConfig(
            arc_enabled=True,
            arc_listen_port=port_mod,
            arc_noise_initiator=True,
            arc_peers=[
                ArcPeerPin(host="127.0.0.1", port=port_a, label="a", enabled=True),
                ArcPeerPin(host="127.0.0.1", port=port_b, label="b", enabled=True),
            ],
        )
        mod = ArcModule(lambda: cfg, service=_Sink())
        far_a = ArcPeerSession(_Sink())
        far_b = ArcPeerSession(_Sink())
        resp_a = ArcUdpHub(
            [ArcHubPeerSpec(key="m", host="127.0.0.1", port=port_mod, session=far_a)],
            listen_port=port_a,
            initiator=False,
        )
        resp_b = ArcUdpHub(
            [ArcHubPeerSpec(key="m", host="127.0.0.1", port=port_mod, session=far_b)],
            listen_port=port_b,
            initiator=False,
        )
        await resp_a.start()
        await resp_b.start()
        await mod.start_transport()
        try:
            for _ in range(80):
                if mod.status().get("ready_peers") == 2:
                    break
                await asyncio.sleep(0.05)
            assert mod.status()["ready_peers"] == 2
            # Simulate reconcile: start() must not wipe ready_peers.
            mod.start()
            assert mod.status()["ready_peers"] == 2
            assert far_a.session_ready and far_b.session_ready
            transport = mod.status()["transport"]
            assert transport is not None
            assert transport["peer_count"] == 2
        finally:
            await mod.stop_transport()
            await resp_a.stop()
            await resp_b.stop()

    asyncio.run(scenario())
