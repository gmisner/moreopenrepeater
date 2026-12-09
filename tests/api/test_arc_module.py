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
    assert status["allstar_gateway"]["phase"] == 5
    assert status["allstar_gateway"]["wired"] is False
    assert status["allstar_gateway"]["ami"]["enabled"] is False
    assert status["dmr_gateway"]["phase"] == 5
    assert status["dmr_gateway"]["wired"] is False
    assert status["dmr_gateway"]["link"]["enabled"] is False
    assert status["echolink_gateway"]["phase"] == 5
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
