"""Arc ↔ DMR gateway — phase 1 (#393 / ADR 0012)."""
from __future__ import annotations

from api.arc_dmr_gateway import GMRS_REFUSE, ArcDmrGateway, gateway_status


def test_status_disabled_by_default():
    status = gateway_status({})
    assert status["enabled"] is False
    assert status["phase"] == 1
    assert status["wired"] is False
    assert status["wanted"] is False
    assert status["link_audio"] == "dedicated"
    assert status["profile"] == "openarc.dmr.v0"


def test_enabled_wanted_and_gmrs_refuse():
    ok = ArcDmrGateway({"arc_dmr_gateway_enabled": True}).status()
    assert ok["enabled"] is True
    assert ok["wanted"] is True
    assert ok["refused"] is None

    refused = ArcDmrGateway(
        {"arc_dmr_gateway_enabled": True, "gmrs_mode": True}
    ).status()
    assert refused["wanted"] is False
    assert refused["refused"] == GMRS_REFUSE
