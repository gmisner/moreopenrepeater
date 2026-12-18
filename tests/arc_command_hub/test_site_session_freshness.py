"""Mock site-session freshness + lab control (#604 / ADR 0018)."""
from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from websockets.asyncio.client import connect

from arc_command_hub.auth import LabJWTVerifier, admit_bearer
from arc_command_hub.config import HubSettings
from arc_command_hub.hub import CommandHub
from arc_command_hub.lab_tokens import LAB_AUDIENCE, LAB_ISSUER, lab_jwks, mint_access_token
from arc_command_hub.mock_sites import MockSiteDirectory
from arc_command_hub.signaling_wss import LabSignalingServer
from arc_command_hub.site_session_control import (
    ControlBatchError,
    SiteSessionControlService,
    SiteSessionControlSettings,
    apply_external_site_session_commands,
    parse_control_document,
    validate_external_commands,
)
from contracts.arc_command_client import (
    ACTIVE_TX_LEASE_TTL_S,
    ChannelState,
    SessionLeaseGrant,
    TxDecision,
    TxStatus,
)


class _SnapshotFencingSites(MockSiteDirectory):
    """Simulate control interleave after eligibility observe, before generation bind."""

    def site_channel_snapshot(self, channel_id: str, hub_monotonic_now_s: float):
        snap = super().site_channel_snapshot(channel_id, hub_monotonic_now_s)
        self.mark_disconnected(snap.site_id)
        self.touch_site(snap.site_id, hub_monotonic_now_s)
        return snap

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


def _write_control(path: Path, revision: int, commands: list[dict]) -> None:
    path.write_text(json.dumps({"revision": revision, "commands": commands}), encoding="utf-8")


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


def test_grant_binds_atomic_snapshot_generation_under_control_race():
    clock = _Clock(NOW)
    sites = _SnapshotFencingSites(("site_27175",))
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
    grant = SessionLeaseGrant.model_validate(hub.terminate(_hello())[1])
    decision = TxDecision.model_validate(
        hub.terminate(_tx(lease_token=grant.lease_token, wire_nonce="nonce_snap_fence_01"))[0]
    )
    gid = decision.grant_id
    assert decision.status is TxStatus.GRANTED and gid
    assert not hub.tx_grant_valid(gid)


def test_tx_grant_invalid_immediately_when_session_generation_changes():
    clock = _Clock(NOW)
    hub = _hub(clock)
    grant = SessionLeaseGrant.model_validate(hub.terminate(_hello())[1])
    decision = TxDecision.model_validate(hub.terminate(_tx(lease_token=grant.lease_token))[0])
    gid = decision.grant_id
    assert gid and hub.tx_grant_valid(gid)
    hub.sites.mark_disconnected("site_27175")
    assert not hub.tx_grant_valid(gid)


def test_prune_expired_grant_drops_binding_and_lease_registry():
    clock = _Clock(NOW)
    hub = _hub(clock)
    grant = SessionLeaseGrant.model_validate(hub.terminate(_hello())[1])
    decision = TxDecision.model_validate(hub.terminate(_tx(lease_token=grant.lease_token))[0])
    gid = decision.grant_id
    assert gid
    assert hub._tx_leases.is_valid(gid, clock.now())
    clock.advance(ACTIVE_TX_LEASE_TTL_S + 0.01)
    hub._prune_tx_grant_bindings()
    assert gid not in hub._tx_grant_bindings
    assert not hub._tx_leases.is_valid(gid, clock.now())


def test_grant_not_renewable_after_disconnect_and_site_recovery():
    clock = _Clock(NOW)
    hub = _hub(clock)
    grant = SessionLeaseGrant.model_validate(hub.terminate(_hello())[1])
    decision = TxDecision.model_validate(hub.terminate(_tx(lease_token=grant.lease_token))[0])
    gid = decision.grant_id
    assert gid
    hub.sites.mark_disconnected("site_27175")
    hub.sites.touch_site("site_27175", clock.mono())
    hub.terminate(
        {
            "kind": "tx.lease.renew",
            "header": {
                "schema_version": 1,
                "message_id": "renewmsg00112233445566778899ccdd",
                "emitted_at": clock.now().isoformat().replace("+00:00", "Z"),
                "boot_id": "sessboot0000000000000000000001",
                "seq": 22,
                "source": {"module": "arc-cmd-client", "version": "0.0.0-draft"},
            },
            "lease_token": grant.lease_token,
            "grant_id": gid,
            "wire_nonce": "nonce_renew_recovered_01",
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
    _write_control(path, 1, [{"op": "touch", "site_id": "site_27175"}])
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


def test_control_file_requires_strictly_increasing_revision(tmp_path):
    mono = [10.0]
    sites = MockSiteDirectory(("site_27175",))
    path = tmp_path / "site_session.json"
    svc = SiteSessionControlService(
        sites=sites,
        settings=SiteSessionControlSettings(control_file=str(path), poll_interval_s=0.05),
        _monotonic=lambda: mono[0],
    )
    svc.apply_revision(1, [{"op": "touch", "site_id": "site_27175"}], monotonic_now=mono[0])
    sites.mark_disconnected("site_27175")
    _write_control(path, 1, [{"op": "touch", "site_id": "site_27175"}])
    svc.start()
    try:
        time.sleep(0.2)
        assert sites.channel_state("site_27175.main", mono[0]) is ChannelState.OFFLINE
    finally:
        svc.stop()


def test_control_rejects_invalid_batch_without_state_change():
    sites = MockSiteDirectory(("site_27175",))
    sites.touch_all(1.0)
    assert sites.channel_state("site_27175.main", 1.0) is ChannelState.ONLINE
    svc = SiteSessionControlService(
        sites=sites,
        settings=SiteSessionControlSettings(control_file="/dev/null"),
        _monotonic=lambda: 1.0,
    )
    with pytest.raises(ControlBatchError, match="monotonic_s"):
        svc.apply_revision(1, [{"op": "touch", "site_id": "site_27175", "monotonic_s": 0.0}])
    assert sites.channel_state("site_27175.main", 1.0) is ChannelState.ONLINE


def test_unversioned_control_document_rejected():
    with pytest.raises(ValueError, match="revision is required"):
        parse_control_document('{"commands": [{"op": "touch_all"}]}')


def test_control_revision_must_be_true_int_not_bool():
    with pytest.raises(ValueError, match="positive integer"):
        parse_control_document('{"revision": true, "commands": [{"op": "touch_all"}]}')


def test_control_rejects_non_string_op():
    with pytest.raises(ControlBatchError, match="unknown op"):
        validate_external_commands([{"op": 1, "site_id": "site_27175"}])


def test_malformed_control_file_then_valid_revision(tmp_path):
    mono = [1.0]
    sites = MockSiteDirectory(("site_27175",))
    path = tmp_path / "site_session.json"
    path.write_text('{"revision": 1, "commands": [{"op": 1}]}', encoding="utf-8")
    svc = SiteSessionControlService(
        sites=sites,
        settings=SiteSessionControlSettings(control_file=str(path), poll_interval_s=0.05),
        _monotonic=lambda: mono[0],
    )
    svc.start()
    try:
        time.sleep(0.25)
        assert svc._last_revision == 0
        assert sites.site_session_generation("site_27175") == 0
        _write_control(path, 2, [{"op": "touch", "site_id": "site_27175"}])
        deadline = time.time() + 2.0
        while time.time() < deadline:
            if svc._last_revision == 2:
                break
            time.sleep(0.05)
        assert svc._last_revision == 2
        assert sites.channel_state("site_27175.main", mono[0]) is ChannelState.ONLINE
        assert svc._thread is not None and svc._thread.is_alive()
    finally:
        svc.stop()


def test_parse_control_document_batch():
    rev, cmds = parse_control_document('{"revision": 2, "batch": [{"op": "touch_all"}]}')
    assert rev == 2
    assert cmds == [{"op": "touch_all"}]
    sites = MockSiteDirectory(("site_a",))
    apply_external_site_session_commands(sites, validate_external_commands(cmds), monotonic_now=1.0)
    assert sites.channel_state("site_a", 1.0) is ChannelState.ONLINE


def test_shared_control_file_two_clients_disconnect_and_old_grant(tmp_path):
    async def _run() -> None:
        mono = [0.0]
        sites = MockSiteDirectory(("site_27175",))
        sites.touch_all(mono[0])
        control_path = tmp_path / "site_session.json"
        control = SiteSessionControlService(
            sites=sites,
            settings=SiteSessionControlSettings(control_file=str(control_path), poll_interval_s=0.05),
            _monotonic=lambda: mono[0],
        )
        control.start()
        settings = HubSettings(
            hub_id="hub_dispatch_1",
            management_host="127.0.0.1",
            management_port=9280,
            site_ids=("site_27175",),
            oidc_issuer=LAB_ISSUER,
            local_auth_enabled=True,
            signaling_enabled=True,
            signaling_host="127.0.0.1",
            signaling_port=0,
            signaling_path="/signaling",
            signaling_transport="ws",
            signaling_clear_ws_opt_in=True,
            signaling_audience=LAB_AUDIENCE,
        )
        server = LabSignalingServer(
            settings=settings,
            host="127.0.0.1",
            port=0,
            transport="ws",
            clear_ws_opt_in=True,
            jwks_json=lab_jwks(),
            sites=sites,
            _monotonic=lambda: mono[0],
            _now=lambda: NOW,
        )
        await server.start()
        uri = f"ws://127.0.0.1:{server.bound_port}/signaling"
        token = mint_access_token(
            scopes=["monitor", "directory.read", "ptt.request"],
            sites=["site_27175"],
            now=NOW,
        )
        headers = {"Authorization": f"Bearer {token}"}
        try:
            async with connect(uri, additional_headers=headers) as ws_a:
                await ws_a.send(json.dumps(_hello()))
                _ = await ws_a.recv()
                grant_a = SessionLeaseGrant.model_validate(json.loads(await ws_a.recv()))
                await ws_a.send(json.dumps(_tx(lease_token=grant_a.lease_token, wire_nonce="nonce_wss_a_01")))
                dec_a = TxDecision.model_validate(json.loads(await ws_a.recv()))
                gid_a = dec_a.grant_id
                assert gid_a and dec_a.status is TxStatus.GRANTED
                hub_a = server.hub_for_session(server.active_session_ids()[0])
                assert hub_a is not None

                async with connect(uri, additional_headers=headers) as ws_b:
                    await ws_b.send(
                        json.dumps(
                            _hello(header={**_hello()["header"], "message_id": "hello_client_b_site_fresh"})
                        )
                    )
                    _ = await ws_b.recv()
                    grant_b = SessionLeaseGrant.model_validate(json.loads(await ws_b.recv()))

                    _write_control(control_path, 1, [{"op": "disconnect", "site_id": "site_27175"}])
                    deadline = time.time() + 2.0
                    while time.time() < deadline:
                        if sites.channel_state("site_27175.main", mono[0]) is ChannelState.OFFLINE:
                            break
                        await asyncio.sleep(0.05)
                    assert sites.channel_state("site_27175.main", mono[0]) is ChannelState.OFFLINE

                    await ws_b.send(json.dumps(_tx(lease_token=grant_b.lease_token, wire_nonce="nonce_wss_b_off")))
                    dec_b = TxDecision.model_validate(json.loads(await ws_b.recv()))
                    assert dec_b.status is TxStatus.DENIED
                    assert dec_b.error is not None and dec_b.error.code == "tx.destination_offline"

                    _write_control(control_path, 2, [{"op": "touch", "site_id": "site_27175"}])
                    deadline = time.time() + 2.0
                    while time.time() < deadline:
                        if sites.channel_state("site_27175.main", mono[0]) is ChannelState.ONLINE:
                            break
                        await asyncio.sleep(0.05)
                    assert sites.channel_state("site_27175.main", mono[0]) is ChannelState.ONLINE

                    await ws_a.send(
                        json.dumps(
                            {
                                "kind": "tx.lease.renew",
                                "header": {
                                    "schema_version": 1,
                                    "message_id": "renew_wss_old_grant_0011223344",
                                    "emitted_at": NOW.isoformat().replace("+00:00", "Z"),
                                    "boot_id": "sessboot0000000000000000000001",
                                    "seq": 30,
                                    "source": {"module": "arc-cmd-client", "version": "0.0.0-draft"},
                                },
                                "lease_token": grant_a.lease_token,
                                "grant_id": gid_a,
                                "wire_nonce": "nonce_renew_old_session",
                            }
                        )
                    )
                    await asyncio.sleep(0.05)
                    assert hub_a is not None and not hub_a.tx_grant_valid(gid_a)
        finally:
            await server.stop()
            control.stop()

    asyncio.run(_run())