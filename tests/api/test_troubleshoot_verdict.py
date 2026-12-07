import pytest
from fastapi.testclient import TestClient

from api.app import create_app
from api.service import RepeaterService
from api.troubleshoot_verdict import VERDICTS, classify_idle, classify_troubleshoot
from controller.state_machine import RepeaterConfig

DEAD_RX = {
    "side_under_test": "local",
    "roles_confirmed": True,
    "local": {"running": True, "idle_rx_db": -120.0, "sample_rms_dbfs": -120.0, "keyed_rx_db": -120.0},
    "link": {"running": True, "idle_rx_db": -62.0},
}

HEALTHY_KEY_UP = {
    "side_under_test": "local",
    "roles_confirmed": True,
    "unplugged_role": "local",
    "vanished_role": "local",
    "local": {"running": True, "idle_rx_db": -62.0, "keyed_rx_db": -18.0, "cos_opened": True, "peer_tx": True},
    "link": {"running": True, "idle_rx_db": -60.0, "heard_rf": True},
}

SWAPPED_CARDS = {
    "side_under_test": "local",
    "roles_confirmed": True,
    "unplugged_role": "local",
    "vanished_role": "link",
    "local": {"running": True, "idle_rx_db": -62.0},
    "link": {"running": True, "idle_rx_db": -60.0},
}

SWAPPED_METERS = {
    "side_under_test": "local",
    "local": {"running": True, "idle_rx_db": -63.0, "keyed_rx_db": -62.0, "cos_opened": False},
    "link": {"running": True, "idle_rx_db": -61.0, "keyed_rx_db": -15.0},
}

LINK_RECEIVING_BLOCKS_TX = {
    "side_under_test": "local",
    "roles_confirmed": True,
    "local": {
        "running": True,
        "idle_rx_db": -64.0,
        "keyed_rx_db": -20.0,
        "cos_opened": True,
        "peer_tx": False,
        "peer_receiving": True,
    },
    "link": {"running": True, "idle_rx_db": -55.0},
}

COS_CLOSED = {
    "side_under_test": "link",
    "local": {"running": True, "idle_rx_db": -60.0},
    "link": {"running": True, "idle_rx_db": -66.0, "keyed_rx_db": -30.0, "cos_opened": False},
}


def test_dead_digirig_rx_when_the_input_is_digital_silence():
    result = classify_troubleshoot(DEAD_RX)
    assert result["verdict"] == "dead_digirig_rx"
    assert result["side"] == "local"
    assert "EXT SP" in result["action"]
    assert result["idle"] == {"local": "dead", "link": "noise"}


def test_dead_digirig_rx_from_idle_alone_before_the_key_up():
    snapshot = {"local": {"running": True, "idle_rx_db": -95.0}, "link": {}}
    assert classify_troubleshoot(snapshot)["verdict"] == "dead_digirig_rx"


def test_healthy_key_up():
    result = classify_troubleshoot(HEALTHY_KEY_UP)
    assert result["verdict"] == "healthy"
    assert "transmitted" in result["reasons"][0]


def test_swapped_cards_from_the_unplug_test():
    result = classify_troubleshoot(SWAPPED_CARDS)
    assert result["verdict"] == "roles_swapped"
    assert "linked radio" in result["reasons"][0]


def test_swapped_cards_when_rf_into_one_radio_moves_the_other_meter():
    assert classify_troubleshoot(SWAPPED_METERS)["verdict"] == "roles_swapped"


def test_operator_says_the_roles_do_not_match():
    assert classify_troubleshoot({**HEALTHY_KEY_UP, "roles_confirmed": False})["verdict"] == "roles_swapped"


def test_unplugged_card_mor_does_not_use():
    result = classify_troubleshoot({**SWAPPED_CARDS, "vanished_role": "none"})
    assert result["verdict"] == "roles_swapped"
    assert "isn't using" in result["reasons"][0]


def test_link_receiving_blocks_the_link_transmitter():
    result = classify_troubleshoot(LINK_RECEIVING_BLOCKS_TX)
    assert result["verdict"] == "cos_ok_no_peer_tx"
    assert any("simplex guard" in reason for reason in result["reasons"])


def test_peer_keyed_but_no_rf_heard_is_a_tx_path_fault():
    snapshot = {**HEALTHY_KEY_UP, "link": {**HEALTHY_KEY_UP["link"], "heard_rf": False}}
    assert classify_troubleshoot(snapshot)["verdict"] == "cos_ok_no_peer_tx"


def test_rx_ok_but_cos_closed_on_the_link_side():
    result = classify_troubleshoot(COS_CLOSED)
    assert result["verdict"] == "rx_ok_cos_closed"
    assert result["side"] == "link"


@pytest.mark.parametrize(
    "snapshot",
    [
        {},
        {"local": {"running": True, "idle_rx_db": -60.0}},
        {"local": {"running": False, "error": "couldn't open audio devices"}},
        {"local": {"running": True, "idle_rx_db": -60.0, "keyed_rx_db": -59.0}, "link": {"idle_rx_db": -60.0}},
        {"side_under_test": "link", "link_enabled": False},
    ],
)
def test_inconclusive_until_the_steps_give_enough(snapshot):
    assert classify_troubleshoot(snapshot)["verdict"] == "inconclusive"


def test_local_only_station_is_healthy_without_a_peer():
    snapshot = {
        "link_enabled": False,
        "local": {"running": True, "idle_rx_db": -62.0, "keyed_rx_db": -20.0, "cos_opened": True},
    }
    assert classify_troubleshoot(snapshot)["verdict"] == "healthy"


def test_idle_bands():
    assert [classify_idle(db) for db in (None, -120.0, -90.0, -80.0, -60.0, -40.0)] == [
        "unknown", "dead", "dead", "quiet", "noise", "hot",
    ]


def test_every_verdict_has_copy():
    seen = {
        classify_troubleshoot(s)["verdict"]
        for s in (DEAD_RX, HEALTHY_KEY_UP, SWAPPED_CARDS, LINK_RECEIVING_BLOCKS_TX, COS_CLOSED, {})
    }
    assert seen == set(VERDICTS)


def make_client():
    service = RepeaterService(config=RepeaterConfig(), clock=lambda: 0.0)
    app = create_app(service=service, start_background_tick=False)
    return TestClient(app)


def test_verdict_endpoint_matches_the_classifier():
    client = make_client()
    for snapshot in (DEAD_RX, HEALTHY_KEY_UP, SWAPPED_CARDS, LINK_RECEIVING_BLOCKS_TX, COS_CLOSED):
        response = client.post("/api/audio/troubleshoot/verdict", json=snapshot)
        assert response.status_code == 200, response.text
        assert response.json()["verdict"] == classify_troubleshoot(snapshot)["verdict"]


def test_verdict_endpoint_rejects_an_unknown_side():
    response = make_client().post("/api/audio/troubleshoot/verdict", json={"side_under_test": "both"})
    assert response.status_code == 422
