"""ARC Command client contract harness (#523). Simulation only."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

from contracts.arc_command_client import (
    ARC_COMMAND_SCHEMA_VERSION,
    ClientCodec,
    ClientHello,
    HubWelcome,
    LeaseRegistry,
    LeaseScope,
    MediaOffer,
    ProtocolVersion,
    ReplayGuard,
    TxRequest,
    TxStatus,
    arc_command_adapter,
    is_protocol_compatible,
    negotiate_media,
    parse_arc_command_message,
    screen_tx_request,
)
from contracts.transmit import IdempotencyLedger

FIXTURES = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 12, 14, 20, 1, 0, tzinfo=timezone.utc)


def _load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text())


@pytest.mark.parametrize(
    "fixture_name,model",
    [
        ("arc_command_client_hello.json", ClientHello),
        ("arc_command_hub_welcome.json", HubWelcome),
        ("arc_command_tx_request.json", TxRequest),
    ],
)
def test_acc_c_001_golden_fixtures_round_trip(fixture_name, model):
    """ACC-C-001: golden JSON parses and round-trips."""
    data = _load(fixture_name)
    msg = model.model_validate(data)
    again = model.model_validate_json(msg.model_dump_json())
    assert again == msg


def test_acc_c_002_protocol_compatibility():
    """ACC-C-002: major must match; client minor cannot exceed hub."""
    hub = ProtocolVersion(major=0, minor=1)
    assert is_protocol_compatible(ProtocolVersion(major=0, minor=1), hub)
    assert is_protocol_compatible(ProtocolVersion(major=0, minor=0), hub)
    assert not is_protocol_compatible(ProtocolVersion(major=0, minor=2), hub)
    assert not is_protocol_compatible(ProtocolVersion(major=1, minor=0), hub)


def test_acc_c_003_negotiate_media_prefers_hub_order():
    """ACC-C-003: codec overlap picks hub preference order."""
    offer = MediaOffer(codecs=[ClientCodec.LPCM16_8K, ClientCodec.OPUS_NB], frame_ms=20)
    profile = negotiate_media(offer, [ClientCodec.OPUS_WB, ClientCodec.OPUS_NB])
    assert profile.codec is ClientCodec.OPUS_NB
    with pytest.raises(ValueError, match="no_codec_overlap"):
        negotiate_media(MediaOffer(codecs=[ClientCodec.LPCM16_16K], frame_ms=20), [ClientCodec.OPUS_NB])


def _tx_request(**overrides) -> TxRequest:
    base = _load("arc_command_tx_request.json")
    base.update(overrides)
    return TxRequest.model_validate(base)


def test_acc_c_004_tx_expired():
    """ACC-C-004: past deadline → expired."""
    req = _tx_request()
    ledger = IdempotencyLedger()
    replay = ReplayGuard()
    leases = LeaseRegistry()
    leases.grant(
        req.lease_token,
        NOW + timedelta(minutes=5),
        {LeaseScope.PTT_REQUEST},
        NOW,
    )
    late = NOW + timedelta(seconds=35)
    leases.heartbeat(req.lease_token, NOW + timedelta(seconds=10))
    status, err = screen_tx_request(req, late, ledger, replay, leases)
    assert status is TxStatus.EXPIRED
    assert err is not None and err.code == "tx.expired"


def test_acc_c_005_tx_duplicate_idempotency():
    """ACC-C-005: repeated idempotency key → duplicate."""
    req = _tx_request()
    ledger = IdempotencyLedger()
    replay = ReplayGuard()
    leases = LeaseRegistry()
    leases.grant(
        req.lease_token,
        NOW + timedelta(minutes=5),
        {LeaseScope.PTT_REQUEST},
        NOW,
    )
    s1, _ = screen_tx_request(req, NOW, ledger, replay, leases)
    assert s1 is TxStatus.GRANTED
    req2 = _tx_request(wire_nonce="nonce998877665544")
    s2, _ = screen_tx_request(req2, NOW, ledger, replay, leases)
    assert s2 is TxStatus.DUPLICATE


def test_acc_c_006_replay_guard_rejects_nonce():
    """ACC-C-006: duplicate wire_nonce → denied replay."""
    replay = ReplayGuard()
    assert replay.check_and_record("nonce001122334455", NOW)
    assert not replay.check_and_record("nonce001122334455", NOW)


def test_acc_c_007_lease_expiry_and_heartbeat():
    """ACC-C-007: missed heartbeats invalidate lease."""
    leases = LeaseRegistry(heartbeat_interval_s=2.0, miss_limit=2)
    token = "lease_token_abc123def456ghi789"
    leases.grant(token, NOW + timedelta(minutes=5), {LeaseScope.PTT_REQUEST}, NOW)
    assert leases.validate(token, LeaseScope.PTT_REQUEST, NOW)
    stale = NOW + timedelta(seconds=5)
    assert not leases.validate(token, LeaseScope.PTT_REQUEST, stale)


def test_acc_c_008_reconnect_revokes_leases():
    """ACC-C-008: after hub revoke_all, TX denied."""
    req = _tx_request()
    ledger = IdempotencyLedger()
    replay = ReplayGuard()
    leases = LeaseRegistry()
    leases.grant(
        req.lease_token,
        NOW + timedelta(minutes=5),
        {LeaseScope.PTT_REQUEST},
        NOW,
    )
    leases.revoke_all()
    status, err = screen_tx_request(req, NOW, ledger, replay, leases)
    assert status is TxStatus.DENIED
    assert err is not None and err.code == "lease.invalid"


def test_acc_c_009_malformed_messages_rejected():
    """ACC-C-009: wrong kind / missing fields fail validation."""
    hello = _load("arc_command_client_hello.json")
    hello["kind"] = "tx.request"
    with pytest.raises(ValidationError):
        parse_arc_command_message(hello)
    bad = dict(hello)
    bad["kind"] = "client.hello"
    del bad["client_install_id"]
    with pytest.raises(ValidationError):
        ClientHello.model_validate(bad)


def test_acc_c_010_schema_shape_matches_models():
    """ACC-C-010: published schema discriminator kinds match adapter."""
    schema = json.loads(
        (Path(__file__).resolve().parents[2] / "docs/contracts/schema/arc_command_message.v1.json").read_text()
    )
    kinds = set(schema.get("discriminator", {}).get("mapping", {}))
    assert "client.hello" in kinds
    assert "tx.request" in kinds
    assert kinds == set(arc_command_adapter.json_schema()["discriminator"]["mapping"])


def test_replay_denied_via_screen_tx():
    req = _tx_request()
    ledger = IdempotencyLedger()
    replay = ReplayGuard()
    leases = LeaseRegistry()
    leases.grant(
        req.lease_token,
        NOW + timedelta(minutes=5),
        {LeaseScope.PTT_REQUEST},
        NOW,
    )
    status, err = screen_tx_request(req, NOW, ledger, replay, leases)
    assert status is TxStatus.GRANTED
    status2, err2 = screen_tx_request(req, NOW, ledger, replay, leases)
    assert status2 is TxStatus.DENIED
    assert err2 is not None and err2.code == "tx.replay_rejected"


def test_schema_version_constant():
    assert ARC_COMMAND_SCHEMA_VERSION == 1
    hello = ClientHello.model_validate(_load("arc_command_client_hello.json"))
    assert hello.header.schema_version == ARC_COMMAND_SCHEMA_VERSION