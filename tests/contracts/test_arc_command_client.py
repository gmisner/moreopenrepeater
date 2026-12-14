"""ARC Command client contract harness (#523). Simulation only."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

from contracts.arc_command_client import (
    ACTIVE_TX_LEASE_INITIAL_S,
    ACTIVE_TX_LEASE_RENEWAL_S,
    ACTIVE_TX_LEASE_TTL_S,
    ARC_COMMAND_SCHEMA_VERSION,
    DEFAULT_OFFLINE_AFTER_S,
    DEFAULT_STALE_AFTER_S,
    ActiveTxLeaseRegistry,
    ChannelFreshnessPolicy,
    ChannelState,
    ClientAuthMethod,
    ClientCodec,
    ClientHello,
    HubWelcome,
    LeaseRegistry,
    LeaseScope,
    MediaOffer,
    MediaTransport,
    ProtocolVersion,
    ReplayGuard,
    SpeakerIdentity,
    TxRequest,
    TxStatus,
    arc_command_adapter,
    channel_state_from_last_seen,
    channel_state_from_site_session_age,
    client_auth_method_allowed,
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
    data = _load(fixture_name)
    msg = model.model_validate(data)
    again = model.model_validate_json(msg.model_dump_json())
    assert again == msg


def test_acc_c_002_protocol_compatibility():
    hub = ProtocolVersion(major=0, minor=1)
    assert is_protocol_compatible(ProtocolVersion(major=0, minor=1), hub)
    assert is_protocol_compatible(ProtocolVersion(major=0, minor=0), hub)
    assert not is_protocol_compatible(ProtocolVersion(major=0, minor=2), hub)
    assert not is_protocol_compatible(ProtocolVersion(major=1, minor=0), hub)


def test_acc_c_003_negotiate_media_prefers_hub_order():
    offer = MediaOffer(
        codecs=[ClientCodec.LPCM16_8K, ClientCodec.OPUS_NB],
        frame_ms=20,
        media_transport=MediaTransport.WEBRTC_RTP_SRTP_OPUS,
    )
    profile = negotiate_media(offer, [ClientCodec.OPUS_WB, ClientCodec.OPUS_NB])
    assert profile.codec is ClientCodec.OPUS_NB
    assert profile.media_transport is MediaTransport.WEBRTC_RTP_SRTP_OPUS
    with pytest.raises(ValueError, match="no_codec_overlap"):
        negotiate_media(MediaOffer(codecs=[ClientCodec.LPCM16_16K], frame_ms=20), [ClientCodec.OPUS_NB])


def _tx_request(**overrides) -> TxRequest:
    base = _load("arc_command_tx_request.json")
    base.update(overrides)
    return TxRequest.model_validate(base)


def _grant_lease(req: TxRequest) -> LeaseRegistry:
    leases = LeaseRegistry()
    leases.grant(
        req.lease_token,
        NOW + timedelta(minutes=5),
        {LeaseScope.PTT_REQUEST},
        NOW,
    )
    return leases


def _screen(
    req: TxRequest,
    ledger: IdempotencyLedger,
    replay: ReplayGuard,
    leases: LeaseRegistry,
    *,
    when: datetime | None = None,
    channel_state: ChannelState = ChannelState.ONLINE,
):
    return screen_tx_request(
        req,
        when or NOW,
        ledger,
        replay,
        leases,
        channel_state=channel_state,
    )


def test_acc_c_004_tx_expired():
    req = _tx_request()
    ledger = IdempotencyLedger()
    replay = ReplayGuard()
    leases = _grant_lease(req)
    late = NOW + timedelta(seconds=35)
    leases.heartbeat(req.lease_token, NOW + timedelta(seconds=10))
    status, err = _screen(req, ledger, replay, leases, when=late)
    assert status is TxStatus.EXPIRED
    assert err is not None and err.code == "tx.expired"


def test_acc_c_005_tx_duplicate_idempotency():
    req = _tx_request()
    ledger = IdempotencyLedger()
    replay = ReplayGuard()
    leases = _grant_lease(req)
    s1, _ = _screen(req, ledger, replay, leases)
    assert s1 is TxStatus.GRANTED
    req2 = _tx_request(wire_nonce="nonce998877665544")
    s2, _ = _screen(req2, ledger, replay, leases)
    assert s2 is TxStatus.DUPLICATE


def test_acc_c_006_replay_guard_rejects_nonce():
    replay = ReplayGuard()
    assert replay.check_and_record("nonce001122334455", NOW)
    assert not replay.check_and_record("nonce001122334455", NOW)


def test_acc_c_007_lease_expiry_and_heartbeat():
    leases = LeaseRegistry(heartbeat_interval_s=2.0, miss_limit=2)
    token = "lease_token_abc123def456ghi789"
    leases.grant(token, NOW + timedelta(minutes=5), {LeaseScope.PTT_REQUEST}, NOW)
    assert leases.validate(token, LeaseScope.PTT_REQUEST, NOW)
    stale = NOW + timedelta(seconds=5)
    assert not leases.validate(token, LeaseScope.PTT_REQUEST, stale)


def test_acc_c_008_reconnect_revokes_leases():
    req = _tx_request()
    ledger = IdempotencyLedger()
    replay = ReplayGuard()
    leases = _grant_lease(req)
    leases.revoke_all()
    status, err = _screen(req, ledger, replay, leases)
    assert status is TxStatus.DENIED
    assert err is not None and err.code == "lease.invalid"


def test_acc_c_009_malformed_messages_rejected():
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
    schema = json.loads(
        (Path(__file__).resolve().parents[2] / "docs/contracts/schema/arc_command_message.v1.json").read_text()
    )
    kinds = set(schema.get("discriminator", {}).get("mapping", {}))
    assert "client.hello" in kinds
    assert "tx.lease.renew" in kinds
    assert kinds == set(arc_command_adapter.json_schema()["discriminator"]["mapping"])


def test_acc_c_011_channel_freshness_thresholds():
    policy = ChannelFreshnessPolicy(stale_after_s=DEFAULT_STALE_AFTER_S, offline_after_s=DEFAULT_OFFLINE_AFTER_S)
    seen = NOW - timedelta(seconds=3)
    assert channel_state_from_last_seen(seen, NOW, policy=policy) is ChannelState.ONLINE
    assert (
        channel_state_from_last_seen(NOW - timedelta(seconds=6), NOW, policy=policy) is ChannelState.STALE
    )
    assert (
        channel_state_from_last_seen(NOW - timedelta(seconds=16), NOW, policy=policy) is ChannelState.OFFLINE
    )
    assert channel_state_from_last_seen(seen, NOW, disconnected=True) is ChannelState.OFFLINE


def test_acc_c_012_stale_and_offline_deny_tx_grant():
    leases = LeaseRegistry()
    leases.grant(
        "lease_token_abc123def456ghi789",
        NOW + timedelta(minutes=5),
        {LeaseScope.PTT_REQUEST},
        NOW,
    )
    for n, (state, code) in enumerate(
        (
            (ChannelState.STALE, "tx.destination_stale"),
            (ChannelState.OFFLINE, "tx.destination_offline"),
        )
    ):
        req = _tx_request(wire_nonce=f"nonce_stale_test_{n:02d}", idempotency_key=f"ptt-stale-test-key-{n:02d}0001")
        status, err = screen_tx_request(
            req, NOW, IdempotencyLedger(), ReplayGuard(), leases, channel_state=state
        )
        assert status is TxStatus.DENIED
        assert err is not None and err.code == code


def test_acc_c_013_active_tx_lease_renewal():
    reg = ActiveTxLeaseRegistry(ttl_s=ACTIVE_TX_LEASE_TTL_S, renewal_cadence_s=ACTIVE_TX_LEASE_RENEWAL_S)
    grant_id = "grant00112233445566778899aabbccdd"
    expires = reg.issue(grant_id, NOW)
    assert reg.is_valid(grant_id, NOW)
    assert expires == NOW + timedelta(seconds=ACTIVE_TX_LEASE_TTL_S)
    boundary = NOW + timedelta(seconds=ACTIVE_TX_LEASE_TTL_S)
    assert not reg.is_valid(grant_id, boundary)
    renew_at = NOW + timedelta(seconds=0.8)
    assert reg.renew(grant_id, renew_at)
    assert reg.is_valid(grant_id, renew_at + timedelta(seconds=0.99))
    assert not reg.is_valid(grant_id, renew_at + timedelta(seconds=1.0))
    assert ACTIVE_TX_LEASE_RENEWAL_S == 0.25
    assert ACTIVE_TX_LEASE_INITIAL_S == ACTIVE_TX_LEASE_TTL_S


def test_acc_c_014_speaker_ref_opaque_namespace():
    speaker = SpeakerIdentity.model_validate(_load("arc_command_speaker_identity.json"))
    assert speaker.speaker_ref.startswith("speaker:")
    assert speaker.callsign == "K7GMR"
    with pytest.raises(ValidationError):
        SpeakerIdentity.model_validate({**speaker.model_dump(), "speaker_ref": "K7GMR"})


@pytest.mark.parametrize(
    "method",
    [
        "dashboard.token",
        "dashboard.session",
        "api.dashboard_bearer",
    ],
)
def test_acc_c_015_dashboard_auth_rejected(method):
    assert not client_auth_method_allowed(method)
    assert ClientAuthMethod.OIDC_AUTH_CODE_PKCE.value == "oidc.authorization_code.pkce"
    assert client_auth_method_allowed("auth.local.self_hosted") is False


def test_acc_c_016_welcome_auth_policy_forbids_dashboard_tokens():
    welcome = HubWelcome.model_validate(_load("arc_command_hub_welcome.json"))
    assert welcome.auth_policy.dashboard_token_permitted is False
    assert ClientAuthMethod.OIDC_AUTH_CODE_PKCE in welcome.auth_policy.allowed_methods


def test_replay_denied_via_screen_tx():
    req = _tx_request()
    ledger = IdempotencyLedger()
    replay = ReplayGuard()
    leases = _grant_lease(req)
    status, err = _screen(req, ledger, replay, leases)
    assert status is TxStatus.GRANTED
    status2, err2 = _screen(req, ledger, replay, leases)
    assert status2 is TxStatus.DENIED
    assert err2 is not None and err2.code == "tx.replay_rejected"


def test_acc_c_017_implicit_channel_unknown_denies_tx():
    req = _tx_request()
    status, err = screen_tx_request(
        req, NOW, IdempotencyLedger(), ReplayGuard(), _grant_lease(req)
    )
    assert status is TxStatus.DENIED
    assert err is not None and err.code == "tx.destination_unknown"


def test_acc_c_018_late_heartbeat_does_not_revive_session():
    leases = LeaseRegistry(heartbeat_interval_s=2.0, miss_limit=2)
    token = "lease_token_abc123def456ghi789"
    leases.grant(token, NOW + timedelta(minutes=5), {LeaseScope.PTT_REQUEST}, NOW)
    missed = NOW + timedelta(seconds=5)
    assert not leases.validate(token, LeaseScope.PTT_REQUEST, missed)
    assert not leases.heartbeat(token, missed)


def test_acc_c_019_tx_lease_expiry_and_duplicate_renew():
    reg = ActiveTxLeaseRegistry(ttl_s=1.0)
    grant_id = "grant_duplicate_renew_0011223344"
    reg.issue(grant_id, NOW)
    expired_at = NOW + timedelta(seconds=1.0)
    assert not reg.renew(grant_id, expired_at)
    reg.issue(grant_id, NOW)
    assert reg.renew(grant_id, NOW + timedelta(seconds=0.2))
    assert reg.renew(grant_id, NOW + timedelta(seconds=0.3))
    assert reg.is_valid(grant_id, NOW + timedelta(seconds=1.25))
    reg.release(grant_id)
    assert not reg.is_valid(grant_id, NOW)


def test_acc_c_020_site_session_age_monotonic():
    policy = ChannelFreshnessPolicy()
    assert channel_state_from_site_session_age(3.0, policy=policy) is ChannelState.ONLINE
    assert channel_state_from_site_session_age(6.0, policy=policy) is ChannelState.STALE
    assert channel_state_from_site_session_age(16.0, policy=policy) is ChannelState.OFFLINE
    assert channel_state_from_site_session_age(1.0, disconnected=True) is ChannelState.OFFLINE


def test_schema_version_constant():
    assert ARC_COMMAND_SCHEMA_VERSION == 1
    hello = ClientHello.model_validate(_load("arc_command_client_hello.json"))
    assert hello.header.schema_version == ARC_COMMAND_SCHEMA_VERSION
    assert hello.selected_hub_id == "hub_dispatch_1"