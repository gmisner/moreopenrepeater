"""Hub presence.client termination + presence.sites emission (#599)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from arc_command_hub.admission import LabJWTVerifier
from arc_command_hub.auth import AuthenticatedPrincipal, admit_bearer
from arc_command_hub.directory_catalog import site_visible_for_principal
from arc_command_hub.hub import CommandHub
from arc_command_hub.lab_tokens import LAB_AUDIENCE, LAB_ISSUER, lab_jwks, mint_access_token
from arc_command_hub.mock_sites import MockSiteDirectory
from contracts.arc_command_client import (
    ChannelState,
    SessionLeaseGrant,
    SitePresenceBatch,
    TxDecision,
    TxStatus,
)

FIXTURES = Path(__file__).resolve().parents[1] / "contracts" / "fixtures"
NOW = datetime(2026, 12, 14, 20, 1, 0, tzinfo=timezone.utc)


def _load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text())


def _verifier() -> LabJWTVerifier:
    return LabJWTVerifier(hub_audience=LAB_AUDIENCE, issuer=LAB_ISSUER, jwks_json=lab_jwks())


def _admit(hub: CommandHub, *, scopes: list[str], sites: list[str], now: datetime = NOW) -> None:
    token = mint_access_token(scopes=scopes, sites=sites, now=now)
    principal, err = admit_bearer(token, verifier=_verifier(), auth_state=hub.auth_state, now=now)
    assert err is None and principal is not None
    hub.admit_principal(principal)


def _hub(*, mono: float = 0.0) -> CommandHub:
    sites = MockSiteDirectory(("site_27175", "site_1999"))
    sites.touch_all(mono)
    return CommandHub(
        hub_id="hub_dispatch_1",
        sites=sites,
        _now=lambda: NOW,
        _monotonic=lambda: mono,
    )


def _hello() -> dict:
    return _load("arc_command_client_hello.json")


def _presence(**overrides) -> dict:
    payload = _load("arc_command_presence_client.json")
    payload.update(overrides)
    return payload


def test_presence_sites_scoped_to_authorized_sites():
    hub = _hub()
    _admit(hub, scopes=["monitor", "directory.read", "ptt.request"], sites=["site_27175"])
    SessionLeaseGrant.model_validate(hub.terminate(_hello())[1])
    batch = SitePresenceBatch.model_validate(hub.terminate(_presence())[0])
    assert batch.header.request_id == _presence()["header"]["message_id"]
    site_ids = {row.site_id for row in batch.rows}
    assert site_ids == {"site_27175"}
    assert batch.rows[0].active_speaker is None
    stored = hub.client_presence_snapshot()
    assert stored is not None
    assert stored.monitoring_channel_ids == ["site_27175.main", "site_27175.ip"]


def test_presence_filters_monitoring_channels_outside_read_view():
    hub = _hub()
    _admit(hub, scopes=["monitor", "directory.read", "ptt.request"], sites=["site_27175"])
    SessionLeaseGrant.model_validate(hub.terminate(_hello())[1])
    hub.terminate(
        _presence(
            monitoring_channel_ids=[
                "site_27175.main",
                "site_1999.main",
            ]
        )
    )
    stored = hub.client_presence_snapshot()
    assert stored is not None
    assert stored.monitoring_channel_ids == ["site_27175.main"]


def test_presence_requires_monitor_scope_and_lease():
    hub = _hub()
    _admit(hub, scopes=["directory.read", "ptt.request"], sites=["site_27175", "site_1999"])
    SessionLeaseGrant.model_validate(hub.terminate(_hello())[1])
    with pytest.raises(ValueError, match="monitor scope"):
        hub.terminate(_presence())


def test_presence_does_not_refresh_session_lease():
    clock = [NOW]

    def _now() -> datetime:
        return clock[0]

    sites = MockSiteDirectory(("site_27175",))
    sites.touch_all(0.0)
    hub = CommandHub(hub_id="hub_dispatch_1", sites=sites, _now=_now, _monotonic=lambda: 0.0)
    _admit(hub, scopes=["monitor", "ptt.request"], sites=["site_27175"])
    grant = SessionLeaseGrant.model_validate(hub.terminate(_hello())[1])
    clock[0] = NOW + timedelta(seconds=2.5)
    SitePresenceBatch.model_validate(hub.terminate(_presence())[0])
    clock[0] = NOW + timedelta(seconds=5)
    tx = _load("arc_command_tx_request.json")
    tx["lease_token"] = grant.lease_token
    decision = TxDecision.model_validate(hub.terminate(tx)[0])
    assert decision.status is TxStatus.DENIED
    assert decision.error is not None
    assert decision.error.code == "lease.invalid"


def test_site_presence_state_aggregates_channels():
    sites = MockSiteDirectory(("site_27175",))
    sites.touch_site("site_27175", 100.0)
    sites.mark_disconnected("site_27175")
    hub = CommandHub(
        hub_id="hub_dispatch_1",
        sites=sites,
        _now=lambda: NOW,
        _monotonic=lambda: 100.0,
    )
    _admit(hub, scopes=["monitor", "ptt.request"], sites=["site_27175"])
    SessionLeaseGrant.model_validate(hub.terminate(_hello())[1])
    batch = SitePresenceBatch.model_validate(hub.terminate(_presence())[0])
    assert len(batch.rows) == 1
    assert batch.rows[0].state is ChannelState.OFFLINE
    assert batch.rows[0].last_seen_at == NOW


def test_presence_site_allowlist_matches_exact_site_id_not_prefix():
    principal = AuthenticatedPrincipal(
        issuer=LAB_ISSUER,
        subject="operator_lab",
        scopes=frozenset(),
        allowed_sites=frozenset({"repeater_alpha"}),
        expires_at=NOW + timedelta(hours=1),
    )
    assert site_visible_for_principal(principal, "repeater_alpha")
    assert not site_visible_for_principal(principal, "repeater_beta")
    assert not site_visible_for_principal(principal, "hub_dispatch_1")


def test_presence_emits_non_prefixed_sites_by_exact_allowlist():
    sites = MockSiteDirectory(("repeater_alpha", "repeater_beta"))
    sites.touch_all(0.0)
    hub = CommandHub(
        hub_id="hub_dispatch_1",
        sites=sites,
        _now=lambda: NOW,
        _monotonic=lambda: 0.0,
    )
    _admit(hub, scopes=["monitor", "ptt.request"], sites=["repeater_alpha"])
    SessionLeaseGrant.model_validate(hub.terminate(_hello())[1])
    batch = SitePresenceBatch.model_validate(hub.terminate(_presence())[0])
    assert {row.site_id for row in batch.rows} == {"repeater_alpha"}


def test_presence_last_seen_from_monotonic_observation_age():
    sites = MockSiteDirectory(("site_27175",))
    sites.touch_site("site_27175", 94.0)
    hub = CommandHub(
        hub_id="hub_dispatch_1",
        sites=sites,
        _now=lambda: NOW,
        _monotonic=lambda: 100.0,
    )
    _admit(hub, scopes=["monitor", "ptt.request"], sites=["site_27175"])
    SessionLeaseGrant.model_validate(hub.terminate(_hello())[1])
    batch = SitePresenceBatch.model_validate(hub.terminate(_presence())[0])
    expected = NOW - timedelta(seconds=6)
    assert batch.rows[0].last_seen_at == expected
    assert batch.rows[0].state is ChannelState.STALE


def test_presence_dotted_site_id_offline_without_catalog_channel():
    dotted = "repeater.alpha"
    sites = MockSiteDirectory((dotted,))
    sites.touch_site(dotted, 100.0)
    sites.mark_disconnected(dotted)
    hub = CommandHub(
        hub_id="hub_dispatch_1",
        sites=sites,
        _now=lambda: NOW,
        _monotonic=lambda: 100.0,
    )
    _admit(hub, scopes=["monitor", "ptt.request"], sites=[dotted])
    SessionLeaseGrant.model_validate(hub.terminate(_hello())[1])
    batch = SitePresenceBatch.model_validate(hub.terminate(_presence())[0])
    assert len(batch.rows) == 1
    assert batch.rows[0].site_id == dotted
    assert batch.rows[0].state is ChannelState.OFFLINE
    assert batch.rows[0].last_seen_at == NOW


def test_presence_polling_does_not_advance_last_seen():
    sites = MockSiteDirectory(("site_27175",))
    sites.touch_site("site_27175", 80.0)
    hub = CommandHub(
        hub_id="hub_dispatch_1",
        sites=sites,
        _now=lambda: NOW,
        _monotonic=lambda: 100.0,
    )
    _admit(hub, scopes=["monitor", "ptt.request"], sites=["site_27175"])
    SessionLeaseGrant.model_validate(hub.terminate(_hello())[1])
    first = SitePresenceBatch.model_validate(hub.terminate(_presence())[0])
    second = SitePresenceBatch.model_validate(
        hub.terminate(
            _presence(
                header={
                    **_presence()["header"],
                    "message_id": "prescli00000000000000000002",
                    "seq": 3,
                }
            )
        )[0]
    )
    assert second.rows[0].last_seen_at == first.rows[0].last_seen_at
    assert first.rows[0].last_seen_at == NOW - timedelta(seconds=20)