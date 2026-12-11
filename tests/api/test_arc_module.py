"""Arc API module scaffold (ADR 0011) — disabled by default, no RF."""
from __future__ import annotations

import pytest

from api.arc_module import ArcModule, ArcModuleError
from controller.config import RepeaterConfig


def test_default_config_is_disabled():
    cfg = RepeaterConfig()
    assert cfg.arc.arc_enabled is False
    assert cfg.arc.arc_site_id == 0
    assert cfg.arc.arc_spike_loopback is False
    assert cfg.arc.arc_peer_host == ""
    assert cfg.arc.arc_peer_port == 0
    assert cfg.arc.arc_listen_port == 0
    assert cfg.arc.arc_relay_enabled is False
    assert cfg.arc.arc_relay_listen_port == 0
    assert cfg.arc.arc_outbound_relay_host == ""
    assert cfg.arc.arc_outbound_relay_port == 0
    assert cfg.arc.arc_peer_site_id == 0
    assert cfg.arc.arc_tx_codec == "opus_nb"
    assert cfg.arc.arc_peers == []
    assert cfg.arc.arc_allstar_gateway_enabled is False
    assert cfg.arc.arc_dmr_gateway_enabled is False
    assert cfg.arc.arc_echolink_gateway_enabled is False
    assert cfg.arc.arc_allstar_lab_usrp_node == ""
    assert cfg.arc.arc_dmr_lab_usrp_node == ""
    assert cfg.arc.arc_echolink_lab_usrp_node == ""


def test_status_disabled_by_default():
    mod = ArcModule(lambda: RepeaterConfig())
    mod.start()
    status = mod.status()
    assert status["enabled"] is False
    assert status["active"] is False
    assert status["blocked_reason"] == "disabled"
    assert status["link_state"] == "down"
    assert status["started"] is False
    assert status["peers"] == []
    assert status["site_static_key_set"] is False
    assert status["allstar_gateway"]["phase"] == 6
    assert status["allstar_gateway"]["wired"] is False
    assert status["allstar_gateway"]["ami"]["enabled"] is False
    assert status["dmr_gateway"]["phase"] == 6
    assert status["dmr_gateway"]["wired"] is False
    assert status["dmr_gateway"]["link"]["enabled"] is False
    assert status["echolink_gateway"]["phase"] == 6
    assert status["echolink_gateway"]["via"] == "asl_chan_echolink"
    assert status["echolink_gateway"]["link"]["enabled"] is False


def test_enabled_without_gmrs_is_active():
    mod = ArcModule(lambda: RepeaterConfig(arc_enabled=True, arc_site_id=27175))
    mod.start()
    status = mod.status()
    assert status["active"] is True
    assert status["site_id"] == 27175
    assert status["started"] is True
    assert status["blocked_reason"] is None


def test_gmrs_blocks_active_arc():
    mod = ArcModule(lambda: RepeaterConfig(arc_enabled=True, gmrs_mode=True))
    mod.start()
    status = mod.status()
    assert status["enabled"] is True
    assert status["active"] is False
    assert status["blocked_reason"] == "gmrs_wireline_forbidden"
    assert status["started"] is False


def test_spike_requires_flags():
    mod = ArcModule(lambda: RepeaterConfig())
    with pytest.raises(ArcModuleError, match="disabled"):
        mod.run_spike_loopback()

    mod = ArcModule(lambda: RepeaterConfig(arc_enabled=True, gmrs_mode=True, arc_spike_loopback=True))
    with pytest.raises(ArcModuleError, match="GMRS"):
        mod.run_spike_loopback()

    mod = ArcModule(lambda: RepeaterConfig(arc_enabled=True, arc_spike_loopback=False))
    with pytest.raises(ArcModuleError, match="arc_spike_loopback"):
        mod.run_spike_loopback()


def test_spike_loopback_runs_when_flagged():
    mod = ArcModule(lambda: RepeaterConfig(arc_enabled=True, arc_spike_loopback=True))
    assert mod.run_spike_loopback().startswith("arc lan loopback ok")


def test_reconcile_gateway_link_audio_attaches_from_enable_flags():
    """Config auto-start: wanted gateways get dedicated LinkAudio without start_lab."""
    from audio_io.patch import LinkAudio

    class FakeOutput:
        def __init__(self) -> None:
            self.slots: dict[str, LinkAudio | None] = {}

        def set_arc_allstar(self, link):
            self.slots["allstar"] = link

        def set_arc_dmr_gw(self, link):
            self.slots["dmr"] = link

        def set_arc_echolink(self, link):
            self.slots["echolink"] = link

    class FakeService:
        def __init__(self) -> None:
            self.audio_output = FakeOutput()
            self.renderer = type("R", (), {"sample_rate": 16000})()

        def handle_link_event(self, event) -> None:
            return None

    service = FakeService()
    cfg = {"arc_dmr_gateway_enabled": True, "arc_echolink_gateway_enabled": True}
    mod = ArcModule(lambda: cfg, service=service)
    assert mod.status()["dmr_gateway"]["link_audio"] == "dedicated"

    mod.reconcile_gateway_link_audio()

    assert mod.status()["dmr_gateway"]["link_audio"] == "attached"
    assert mod.status()["echolink_gateway"]["link_audio"] == "attached"
    assert mod.status()["allstar_gateway"]["link_audio"] == "dedicated"
    assert isinstance(service.audio_output.slots.get("dmr"), LinkAudio)
    assert isinstance(service.audio_output.slots.get("echolink"), LinkAudio)
    assert service.audio_output.slots.get("allstar") is None

    # Idempotent — second reconcile must not clear the bus.
    first = service.audio_output.slots["dmr"]
    mod.reconcile_gateway_link_audio()
    assert service.audio_output.slots["dmr"] is first

    cfg["arc_dmr_gateway_enabled"] = False
    mod.reconcile_gateway_link_audio()
    assert mod.status()["dmr_gateway"]["link_audio"] == "dedicated"
    assert service.audio_output.slots.get("dmr") is None


def test_reconcile_gateway_link_audio_skips_gmrs():
    class FakeService:
        audio_output = type("O", (), {})()
        renderer = type("R", (), {"sample_rate": 16000})()

        def handle_link_event(self, event) -> None:
            return None

    mod = ArcModule(
        lambda: {"arc_dmr_gateway_enabled": True, "gmrs_mode": True},
        service=FakeService(),
    )
    mod.reconcile_gateway_link_audio()
    assert mod.status()["dmr_gateway"]["wanted"] is False
    assert mod.status()["dmr_gateway"]["link_audio"] == "dedicated"


def test_reconcile_gateway_labs_requires_endpoints():
    """Enable alone does not open lab UDP; node + arc_peer host:port required (ADR 0013)."""
    import asyncio

    class FakeService:
        audio_output = type("O", (), {})()
        renderer = type("R", (), {"sample_rate": 16000})()

        def handle_link_event(self, event) -> None:
            return None

    async def scenario() -> None:
        cfg = {"arc_dmr_gateway_enabled": True}
        mod = ArcModule(lambda: cfg, service=FakeService())
        await mod.reconcile_gateway_labs()
        assert mod.status()["dmr_gateway"]["running"] is False

        cfg["arc_dmr_lab_usrp_node"] = "127.0.0.1:34111"
        cfg["arc_dmr_lab_arc_peer"] = "127.0.0.1:32111"
        await mod.reconcile_gateway_labs()
        assert mod.status()["dmr_gateway"]["running"] is True
        assert mod._lab_bindings.get("dmr") == ("", "127.0.0.1:34111", "127.0.0.1:32111")

        # Idempotent — same key leaves the lab running.
        await mod.reconcile_gateway_labs()
        assert mod.status()["dmr_gateway"]["running"] is True

        cfg["arc_dmr_lab_usrp_node"] = ""
        await mod.reconcile_gateway_labs()
        assert mod.status()["dmr_gateway"]["running"] is False
        assert "dmr" not in mod._lab_bindings

    asyncio.run(scenario())


def test_reconcile_gateway_labs_skips_gmrs():
    import asyncio

    class FakeService:
        audio_output = type("O", (), {})()
        renderer = type("R", (), {"sample_rate": 16000})()

        def handle_link_event(self, event) -> None:
            return None

    async def scenario() -> None:
        mod = ArcModule(
            lambda: {
                "arc_dmr_gateway_enabled": True,
                "gmrs_mode": True,
                "arc_dmr_lab_usrp_node": "127.0.0.1:34111",
                "arc_dmr_lab_arc_peer": "127.0.0.1:32111",
            },
            service=FakeService(),
        )
        await mod.reconcile_gateway_labs()
        assert mod.status()["dmr_gateway"]["wanted"] is False
        assert mod.status()["dmr_gateway"]["running"] is False

    asyncio.run(scenario())


def test_parse_host_port():
    from api.arc_usrp_lab import parse_host_port

    assert parse_host_port("") is None
    assert parse_host_port("bogus") is None
    assert parse_host_port(":abc") is None
    assert parse_host_port("127.0.0.1:99999") is None
    assert parse_host_port("127.0.0.1:34101") == ("127.0.0.1", 34101)
    assert parse_host_port(":0") == ("127.0.0.1", 0)
