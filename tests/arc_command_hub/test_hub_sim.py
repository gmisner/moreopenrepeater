"""ARC Command Hub scaffold — simulation only (#543)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from arc_command_hub.auth import LabJWTVerifier, admit_bearer
from arc_command_hub.hub import CommandHub
from arc_command_hub.mock_sites import MockSiteDirectory
from arc_command_hub.lab_tokens import LAB_AUDIENCE, LAB_ISSUER, lab_jwks, mint_access_token
from contracts.arc_command_client import (
    ACTIVE_TX_LEASE_TTL_S,
    ClientCodec,
    HubWelcome,
    LeaseScope,
    MediaNegotiateAnswer,
    SessionLeaseDenied,
    SessionLeaseGrant,
    TxDecision,
    TxStatus,
)

FIXTURES = Path(__file__).resolve().parents[1] / "contracts" / "fixtures"
NOW = datetime(2026, 12, 14, 20, 1, 0, tzinfo=timezone.utc)


def _load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text())


class _Clock:
    def __init__(self, start: datetime) -> None:
        self._now = start
        self._mono = 0.0

    def advance(self, seconds: float) -> None:
        self._now += timedelta(seconds=seconds)
        self._mono += seconds

    def now(self) -> datetime:
        return self._now

    def mono(self) -> float:
        return self._mono


def _verifier() -> LabJWTVerifier:
    return LabJWTVerifier(hub_audience=LAB_AUDIENCE, issuer=LAB_ISSUER, jwks_json=lab_jwks())


def _lab_token(now: datetime = NOW) -> str:
    return mint_access_token(
        scopes=["monitor", "directory.read", "ptt.request"],
        sites=["site_27175", "site_1999"],
        now=now,
    )


def _admit_hub(hub: CommandHub, now: datetime) -> None:
    token = _lab_token(now)
    principal, err = admit_bearer(token, verifier=_verifier(), auth_state=hub.auth_state, now=now)
    assert err is None and principal is not None
    hub.admit_principal(principal)


def _hub(clock: _Clock | None = None) -> CommandHub:
    clock = clock or _Clock(NOW)
    sites = MockSiteDirectory(("site_27175", "site_1999"))
    sites.touch_all(clock.mono())
    hub = CommandHub(
        hub_id="hub_dispatch_1",
        sites=sites,
        oidc_issuer=LAB_ISSUER,
        hub_audience=LAB_AUDIENCE,
        _now=clock.now,
        _monotonic=clock.mono,
    )
    _admit_hub(hub, clock.now())
    return hub


def _hello(**overrides) -> dict:
    payload = _load("arc_command_client_hello.json")
    payload.update(overrides)
    return payload


def _tx(**overrides) -> dict:
    payload = _load("arc_command_tx_request.json")
    payload.update(overrides)
    return payload


def _media_negotiate(lease_token: str, **overrides) -> dict:
    return {
        "kind": "media.negotiate",
        "header": {
            "schema_version": 1,
            "message_id": "medianeg00112233445566778899ab",
            "emitted_at": "2026-12-14T20:01:00Z",
            "boot_id": "sessboot0000000000000000000001",
            "seq": 14,
            "source": {"module": "arc-cmd-client", "version": "0.0.0-draft"},
        },
        "lease_token": lease_token,
        "offer": {
            "codecs": [ClientCodec.OPUS_WB.value, ClientCodec.OPUS_NB.value],
            "frame_ms": 20,
            "media_transport": "webrtc.rtp.srtp.opus",
        },
        **overrides,
    }


def test_hub_sim_hello_welcome_and_session_lease():
    hub = _hub()
    out = hub.terminate(_hello())
    assert len(out) == 2
    welcome = HubWelcome.model_validate(out[0])
    grant = SessionLeaseGrant.model_validate(out[1])
    assert welcome.hub_id == "hub_dispatch_1"
    assert welcome.header.request_id == _hello()["header"]["message_id"]
    assert welcome.auth_policy.dashboard_token_permitted is False
    assert "site_27175" in welcome.sites
    assert grant.lease_token
    assert LeaseScope.PTT_REQUEST in grant.scopes


def test_hub_sim_media_negotiate_stub_after_lease():
    hub = _hub()
    hello_out = hub.terminate(_hello())
    welcome = HubWelcome.model_validate(hello_out[0])
    assert "webrtc.media.stub" in welcome.capabilities
    grant = SessionLeaseGrant.model_validate(hello_out[1])
    out = hub.terminate(_media_negotiate(grant.lease_token))
    assert len(out) == 1
    answer = MediaNegotiateAnswer.model_validate(out[0])
    assert answer.header.request_id == "medianeg00112233445566778899ab"
    assert answer.profile.codec is ClientCodec.OPUS_WB


def test_hub_sim_media_negotiate_requires_matching_lease():
    hub = _hub()
    hub.terminate(_hello())
    denied = SessionLeaseDenied.model_validate(
        hub.terminate(_media_negotiate("lease_token_abc123def456ghi789"))[0]
    )
    assert denied.error.code == "lease.invalid"


def test_hub_sim_media_negotiate_rejects_quic_reserved():
    hub = _hub()
    grant = SessionLeaseGrant.model_validate(hub.terminate(_hello())[1])
    payload = _media_negotiate(
        grant.lease_token,
        offer={"codecs": [ClientCodec.OPUS_NB.value], "media_transport": "quic.reserved"},
    )
    denied = SessionLeaseDenied.model_validate(hub.terminate(payload)[0])
    assert denied.error.code == "media.transport_rejected"


def test_hub_sim_tx_screen_granted_when_site_fresh():
    hub = _hub()
    grant = SessionLeaseGrant.model_validate(hub.terminate(_hello())[1])
    tx_payload = _tx(lease_token=grant.lease_token)
    decision = TxDecision.model_validate(hub.terminate(tx_payload)[0])
    assert decision.status is TxStatus.GRANTED
    assert decision.grant_id
    assert decision.tx_lease_renewal_s == 0.25


def test_hub_sim_freshness_deny_when_site_stale():
    clock = _Clock(NOW)
    hub = _hub(clock)
    grant = SessionLeaseGrant.model_validate(hub.terminate(_hello())[1])
    clock.advance(6.0)
    hub.sites.touch_site("site_27175", clock.mono() - 6.0)
    decision = TxDecision.model_validate(
        hub.terminate(_tx(lease_token=grant.lease_token, wire_nonce="nonce_fresh_stale_01"))[0]
    )
    assert decision.status is TxStatus.DENIED
    assert decision.error is not None
    assert decision.error.code == "tx.destination_stale"


def test_hub_sim_tx_lease_renew_extends_grant():
    clock = _Clock(NOW)
    hub = _hub(clock)
    grant = SessionLeaseGrant.model_validate(hub.terminate(_hello())[1])
    tx_payload = _tx(lease_token=grant.lease_token)
    decision = TxDecision.model_validate(hub.terminate(tx_payload)[0])
    gid = decision.grant_id
    assert gid
    clock.advance(0.8)
    hub.terminate(
        {
            "kind": "tx.lease.renew",
            "header": {
                "schema_version": 1,
                "message_id": "renewmsg00112233445566778899aabb",
                "emitted_at": clock.now().isoformat().replace("+00:00", "Z"),
                "boot_id": "sessboot0000000000000000000001",
                "seq": 20,
                "source": {"module": "arc-cmd-client", "version": "0.0.0-draft"},
            },
            "lease_token": grant.lease_token,
            "grant_id": gid,
            "wire_nonce": "nonce_renew_0001",
        }
    )
    clock.advance(0.5)
    assert hub.tx_grant_valid(gid)


def test_hub_sim_reconnect_clears_tx_grant():
    clock = _Clock(NOW)
    hub = _hub(clock)
    first = hub.terminate(_hello())
    affinity = HubWelcome.model_validate(first[0]).session_affinity_id
    grant = SessionLeaseGrant.model_validate(first[1])
    decision = TxDecision.model_validate(hub.terminate(_tx(lease_token=grant.lease_token))[0])
    gid = decision.grant_id
    assert gid and hub.tx_grant_valid(gid)
    hub.terminate(
        _hello(
            header={**_hello()["header"], "message_id": "reconnect_hello_0011223344"},
            session_affinity_hint=affinity,
        )
    )
    assert not hub.tx_grant_valid(gid)


def test_hub_sim_wrong_selected_hub_denied():
    hub = _hub()
    out = hub.terminate(_hello(selected_hub_id="hub_other"))
    assert len(out) == 1
    denied = SessionLeaseDenied.model_validate(out[0])
    assert denied.error.code == "hub.selected_mismatch"


def test_hub_sim_active_tx_ttl_boundary():
    clock = _Clock(NOW)
    hub = _hub(clock)
    grant = SessionLeaseGrant.model_validate(hub.terminate(_hello())[1])
    decision = TxDecision.model_validate(hub.terminate(_tx(lease_token=grant.lease_token))[0])
    gid = decision.grant_id
    clock.advance(ACTIVE_TX_LEASE_TTL_S)
    assert gid and not hub.tx_grant_valid(gid)