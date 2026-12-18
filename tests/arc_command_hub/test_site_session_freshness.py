"""Mock site-session freshness + lab control (#604 / ADR 0018)."""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from arc_command_hub.auth import LabJWTVerifier, admit_bearer
from arc_command_hub.hub import CommandHub
from arc_command_hub.lab_tokens import LAB_AUDIENCE, LAB_ISSUER, lab_jwks, mint_access_token
from arc_command_hub.mock_sites import MockSiteDirectory
from arc_command_hub.site_session_control import (
    SiteSessionControlService,
    SiteSessionControlSettings,
    apply_site_session_commands,
    parse_control_document,
    send_socket_command,
)
from contracts.arc_command_client import (
    ChannelState,
    SessionLeaseGrant,
    TxDecision,
    TxStatus,
)

FIX = Path(__file__).resolve().parents[1] / "contracts" / "fixtures"
NOW = datetime(2026, 12, 14, 20, 1, 0, tzinfo=timezone.utc)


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


def _admit_hub(hub: CommandHub, now: datetime) -> None:
    token = mint_access_token(
        scopes=["monitor", "directory.read", "ptt.request"],
        sites=["site_27175", "site_1999"],
        now=now,
    )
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


def _load(name: str) -> dict:
    return json.loads((FIX / name).read_text())


def test_fresh_site_grants_tx():
    hub = _hub()
    grant = SessionLeaseGrant.model_validate(hub.terminate(_hello())[1])
    decision = TxDecision.model_validate(hub.terminate(_tx(lease_token=grant.lease_token))[0])
    assert decision.status is TxStatus.GRANTED


def test_offline_after_15s_denies_tx():
    clock = _Clock(NOW)
    sites = MockSiteDirectory(("site_27175", "site_1999"))
    sites.touch_site("site_27175", clock.mono())
    hub = CommandHub(
        hub_id="hub_dispatch_1",
        sites=sites,
        _now=clock.now,
        _monotonic=clock.mono,
    )
    _admit_hub(hub, clock.now())
    grant = SessionLeaseGrant.model_validate(hub.terminate(_hello())[1])
    clock.advance(16.0)
    decision = TxDecision.model_validate(
        hub.terminate(_tx(lease_token=grant.lease_token, wire_nonce="nonce_offline_16s"))[0]
    )
    assert decision.status is TxStatus.DENIED
    assert decision.error is not None
    assert decision.error.code == "tx.destination_offline"


def test_disconnect_is_offline_immediately():
    clock = _Clock(NOW)
    sites = MockSiteDirectory(("site_27175",))
    sites.touch_site("site_27175", clock.mono())
    hub = CommandHub(hub_id="hub_dispatch_1", sites=sites, _now=clock.now, _monotonic=clock.mono)
    _admit_hub(hub, clock.now())
    grant = SessionLeaseGrant.model_validate(hub.terminate(_hello())[1])
    sites.mark_disconnected("site_27175")
    assert sites.channel_state("site_27175.main", clock.mono()) is ChannelState.OFFLINE
    decision = TxDecision.model_validate(
        hub.terminate(_tx(lease_token=grant.lease_token, wire_nonce="nonce_disconnect_01"))[0]
    )
    assert decision.status is TxStatus.DENIED
    assert decision.error is not None and decision.error.code == "tx.destination_offline"


def test_renew_stops_when_site_goes_stale_mid_hold():
    clock = _Clock(NOW)
    hub = _hub(clock)
    grant = SessionLeaseGrant.model_validate(hub.terminate(_hello())[1])
    tx_payload = _tx(lease_token=grant.lease_token)
    decision = TxDecision.model_validate(hub.terminate(tx_payload)[0])
    gid = decision.grant_id
    assert gid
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
            "wire_nonce": "nonce_renew_ok_01",
        }
    )
    clock.advance(0.5)
    assert hub.tx_grant_valid(gid)
    hub.sites.touch_site("site_27175", clock.mono() - 6.0)
    clock.advance(0.25)
    hub.terminate(
        {
            "kind": "tx.lease.renew",
            "header": {
                "schema_version": 1,
                "message_id": "renewmsg00112233445566778899bbcc",
                "emitted_at": clock.now().isoformat().replace("+00:00", "Z"),
                "boot_id": "sessboot0000000000000000000001",
                "seq": 21,
                "source": {"module": "arc-cmd-client", "version": "0.0.0-draft"},
            },
            "lease_token": grant.lease_token,
            "grant_id": gid,
            "wire_nonce": "nonce_renew_stale_01",
        }
    )
    clock.advance(0.6)
    assert not hub.tx_grant_valid(gid)


def test_handset_signaling_does_not_touch_site_session():
    clock = _Clock(NOW)
    sites = MockSiteDirectory(("site_27175",))
    hub = CommandHub(hub_id="hub_dispatch_1", sites=sites, _now=clock.now, _monotonic=clock.mono)
    _admit_hub(hub, clock.now())
    grant = SessionLeaseGrant.model_validate(hub.terminate(_hello())[1])
    clock.advance(20.0)
    assert sites.channel_state("site_27175.main", clock.mono()) is ChannelState.OFFLINE
    hub.terminate(
        {
            "kind": "session.heartbeat",
            "header": {
                "schema_version": 1,
                "message_id": "heartmsg00112233445566778899aabb",
                "emitted_at": clock.now().isoformat().replace("+00:00", "Z"),
                "boot_id": "sessboot0000000000000000000001",
                "seq": 5,
                "source": {"module": "arc-cmd-client", "version": "0.0.0-draft"},
            },
            "lease_token": grant.lease_token,
        }
    )
    assert sites.channel_state("site_27175.main", clock.mono()) is ChannelState.OFFLINE


def test_control_file_drives_touch(tmp_path):
    mono = [100.0]
    sites = MockSiteDirectory(("site_27175",))
    path = tmp_path / "site_session.json"
    path.write_text(json.dumps({"revision": 1, "commands": [{"op": "touch", "site_id": "site_27175"}]}))
    svc = SiteSessionControlService(
        sites=sites,
        settings=SiteSessionControlSettings(control_file=str(path), poll_interval_s=0.05),
        _monotonic=lambda: mono[0],
    )
    svc.start()
    try:
        deadline = time.time() + 2.0
        while time.time() < deadline:
            if sites.channel_state("site_27175.main", mono[0]) is ChannelState.ONLINE:
                break
            time.sleep(0.05)
        assert sites.channel_state("site_27175.main", mono[0]) is ChannelState.ONLINE
        mono[0] += 6.0
        assert sites.channel_state("site_27175.main", mono[0]) is ChannelState.STALE
    finally:
        svc.stop()


def test_control_socket_disconnect():
    mono = [50.0]
    sites = MockSiteDirectory(("site_27175",))
    sites.touch_all(mono[0])
    sock = f"/tmp/mor604-{os.getpid()}.sock"
    svc = SiteSessionControlService(
        sites=sites,
        settings=SiteSessionControlSettings(control_socket=sock, poll_interval_s=0.1),
        _monotonic=lambda: mono[0],
    )
    svc.start()
    try:
        time.sleep(0.1)
        resp = send_socket_command(sock, {"op": "disconnect", "site_id": "site_27175"})
        assert resp["ok"] is True
        assert sites.channel_state("site_27175.main", mono[0]) is ChannelState.OFFLINE
    finally:
        svc.stop()
        Path(sock).unlink(missing_ok=True)


def test_parse_control_document_batch():
    rev, cmds = parse_control_document(
        '{"revision": 2, "batch": [{"op": "touch_all"}]}'
    )
    assert rev == 2
    assert cmds == [{"op": "touch_all"}]
    sites = MockSiteDirectory(("site_a",))
    apply_site_session_commands(sites, cmds, monotonic_now=1.0)
    assert sites.channel_state("site_a", 1.0) is ChannelState.ONLINE