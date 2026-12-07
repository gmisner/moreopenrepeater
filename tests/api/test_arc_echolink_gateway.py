"""Arc ↔ EchoLink gateway — phase 1 (#393 / ADR 0012)."""
from __future__ import annotations

from api.arc_echolink_gateway import GMRS_REFUSE, ArcEchoLinkGateway, gateway_status


def test_status_disabled_by_default():
    status = gateway_status({})
    assert status["enabled"] is False
    assert status["phase"] == 1
    assert status["wired"] is False
    assert status["wanted"] is False
    assert status["link_audio"] == "dedicated"
    assert status["profile"] == "openarc.echolink.v0"
    assert status["via"] == "asl_chan_echolink"


def test_enabled_wanted_and_gmrs_refuse():
    ok = ArcEchoLinkGateway({"arc_echolink_gateway_enabled": True}).status()
    assert ok["enabled"] is True
    assert ok["wanted"] is True
    assert ok["refused"] is None

    refused = ArcEchoLinkGateway(
        {"arc_echolink_gateway_enabled": True, "gmrs_mode": True}
    ).status()
    assert refused["wanted"] is False
    assert refused["refused"] == GMRS_REFUSE
