"""Socket-level lab signaling tests (#591) — clear WS loopback opt-in only."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

from arc_command_hub.config import HubSettings
from arc_command_hub.lab_tokens import LAB_AUDIENCE, LAB_ISSUER, mint_access_token
from arc_command_hub.signaling_wss import LabSignalingServer, is_loopback_host, validate_signaling_bind
from contracts.arc_command_client import HubWelcome, SessionLeaseDenied, SessionLeaseGrant, TxDecision, TxStatus

FIXTURES = Path(__file__).resolve().parents[1] / "contracts" / "fixtures"
NOW = datetime(2026, 12, 14, 20, 1, 0, tzinfo=timezone.utc)


def _load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text())


def _settings() -> HubSettings:
    return HubSettings(
        hub_id="hub_dispatch_1",
        management_host="127.0.0.1",
        management_port=9280,
        site_ids=("site_27175", "site_1999"),
        oidc_issuer=LAB_ISSUER,
        local_auth_enabled=True,
        signaling_enabled=True,
        signaling_host="127.0.0.1",
        signaling_port=0,
        signaling_path="/signaling",
        signaling_transport="ws",
        signaling_clear_ws_opt_in=True,
    )


def _token(*, now: datetime = NOW, ttl_s: float = 300) -> str:
    return mint_access_token(
        scopes=["monitor", "directory.read", "ptt.request"],
        sites=["site_27175", "site_1999"],
        now=now,
        ttl_s=ttl_s,
        audience=LAB_AUDIENCE,
        issuer=LAB_ISSUER,
    )


def _hello(**overrides) -> dict:
    payload = _load("arc_command_client_hello.json")
    payload.update(overrides)
    return payload


def _tx(lease_token: str, **overrides) -> dict:
    payload = _load("arc_command_tx_request.json")
    payload["lease_token"] = lease_token
    payload.update(overrides)
    return payload


async def _start_server(clock_now: datetime | None = None) -> LabSignalingServer:
    now = clock_now or NOW
    server = LabSignalingServer(
        settings=_settings(),
        host="127.0.0.1",
        port=0,
        path="/signaling",
        transport="ws",
        clear_ws_opt_in=True,
        _now=lambda: now,
    )
    await server.start()
    return server


def test_clear_ws_requires_opt_in_and_loopback():
    assert is_loopback_host("127.0.0.1")
    with pytest.raises(ValueError, match="CLEAR_WS"):
        validate_signaling_bind(host="127.0.0.1", transport="ws", clear_ws_opt_in=False)
    with pytest.raises(ValueError, match="loopback"):
        validate_signaling_bind(host="192.168.1.10", transport="ws", clear_ws_opt_in=True)


def test_wss_requires_ssl_context():
    with pytest.raises(ValueError, match="ssl_context"):

        def _build() -> LabSignalingServer:
            return LabSignalingServer(
                settings=_settings(),
                host="127.0.0.1",
                port=0,
                transport="wss",
                clear_ws_opt_in=False,
                ssl_context=None,
            )

        _build()


def test_rejected_admission_without_bearer():
    async def _run() -> None:
        server = await _start_server()
        uri = f"ws://127.0.0.1:{server.bound_port}/signaling"
        try:
            with pytest.raises(InvalidStatus) as ei:
                async with connect(uri):
                    pass
            assert ei.value.response.status_code == 401
        finally:
            await server.stop()

    asyncio.run(_run())


def test_rejected_admission_expired_token():
    async def _run() -> None:
        server = await _start_server()
        uri = f"ws://127.0.0.1:{server.bound_port}/signaling"
        expired = _token(now=NOW - timedelta(minutes=10), ttl_s=60)
        try:
            with pytest.raises(InvalidStatus) as ei:
                async with connect(uri, additional_headers={"Authorization": f"Bearer {expired}"}):
                    pass
            assert ei.value.response.status_code == 401
        finally:
            await server.stop()

    asyncio.run(_run())


def test_hello_lease_and_ptt_over_socket():
    async def _run() -> None:
        server = await _start_server()
        uri = f"ws://127.0.0.1:{server.bound_port}/signaling"
        headers = {"Authorization": f"Bearer {_token()}"}
        try:
            async with connect(uri, additional_headers=headers) as ws:
                await ws.send(json.dumps(_hello()))
                welcome = HubWelcome.model_validate(json.loads(await asyncio.wait_for(ws.recv(), timeout=2)))
                grant = SessionLeaseGrant.model_validate(json.loads(await asyncio.wait_for(ws.recv(), timeout=2)))
                assert welcome.hub_id == "hub_dispatch_1"
                assert grant.lease_token
                await ws.send(json.dumps(_tx(grant.lease_token)))
                decision = TxDecision.model_validate(json.loads(await asyncio.wait_for(ws.recv(), timeout=2)))
                assert decision.status is TxStatus.GRANTED
                assert decision.grant_id
                sessions = server.active_session_ids()
                assert len(sessions) == 1
                hub = server.hub_for_session(sessions[0])
                assert hub is not None and hub.tx_grant_valid(decision.grant_id)
        finally:
            await server.stop()

    asyncio.run(_run())


def test_close_clears_leases_even_when_idle():
    async def _run() -> None:
        server = await _start_server()
        uri = f"ws://127.0.0.1:{server.bound_port}/signaling"
        headers = {"Authorization": f"Bearer {_token()}"}
        try:
            async with connect(uri, additional_headers=headers) as ws:
                await ws.send(json.dumps(_hello()))
                _ = await ws.recv()
                grant = SessionLeaseGrant.model_validate(json.loads(await ws.recv()))
                await ws.send(json.dumps(_tx(grant.lease_token)))
                decision = TxDecision.model_validate(json.loads(await ws.recv()))
                session_id = server.active_session_ids()[0]
                hub = server.hub_for_session(session_id)
                assert hub is not None and decision.grant_id and hub.tx_grant_valid(decision.grant_id)
                await asyncio.sleep(0.05)
            await asyncio.sleep(0.05)
            assert session_id not in server.active_session_ids()
            assert server.hub_for_session(session_id) is None
        finally:
            await server.stop()

    asyncio.run(_run())


def test_reconnect_requires_fresh_admission_and_does_not_restore_tx():
    async def _run() -> None:
        server = await _start_server()
        uri = f"ws://127.0.0.1:{server.bound_port}/signaling"
        headers = {"Authorization": f"Bearer {_token()}"}
        try:
            async with connect(uri, additional_headers=headers) as ws1:
                await ws1.send(json.dumps(_hello()))
                welcome = HubWelcome.model_validate(json.loads(await ws1.recv()))
                grant = SessionLeaseGrant.model_validate(json.loads(await ws1.recv()))
                await ws1.send(json.dumps(_tx(grant.lease_token)))
                decision = TxDecision.model_validate(json.loads(await ws1.recv()))
                first_grant = decision.grant_id
                affinity = welcome.session_affinity_id
                assert first_grant
            await asyncio.sleep(0.05)
            async with connect(uri, additional_headers=headers) as ws2:
                await ws2.send(
                    json.dumps(
                        _hello(
                            header={**_hello()["header"], "message_id": "reconnecthello0011223344556677"},
                            session_affinity_hint=affinity,
                        )
                    )
                )
                _ = await ws2.recv()
                grant2 = SessionLeaseGrant.model_validate(json.loads(await ws2.recv()))
                await ws2.send(json.dumps(_tx(grant2.lease_token, wire_nonce="nonce_reconnect_tx_01")))
                decision2 = TxDecision.model_validate(json.loads(await ws2.recv()))
                assert decision2.status is TxStatus.GRANTED
                assert decision2.grant_id != first_grant
        finally:
            await server.stop()

    asyncio.run(_run())


def test_disconnect_isolation_two_clients():
    async def _run() -> None:
        server = await _start_server()
        uri = f"ws://127.0.0.1:{server.bound_port}/signaling"
        headers = {"Authorization": f"Bearer {_token()}"}
        try:
            async with connect(uri, additional_headers=headers) as ws_a:
                await ws_a.send(json.dumps(_hello()))
                _ = await ws_a.recv()
                grant_a = SessionLeaseGrant.model_validate(json.loads(await ws_a.recv()))
                await ws_a.send(json.dumps(_tx(grant_a.lease_token, wire_nonce="nonce_iso_a_0001")))
                dec_a = TxDecision.model_validate(json.loads(await ws_a.recv()))
                sid_a = server.active_session_ids()
                assert len(sid_a) == 1
                hub_a = server.hub_for_session(sid_a[0])
                assert hub_a is not None and dec_a.grant_id and hub_a.tx_grant_valid(dec_a.grant_id)

                async with connect(uri, additional_headers=headers) as ws_b:
                    await ws_b.send(
                        json.dumps(
                            _hello(header={**_hello()["header"], "message_id": "hello_client_b_001122334455"})
                        )
                    )
                    _ = await ws_b.recv()
                    _ = SessionLeaseGrant.model_validate(json.loads(await ws_b.recv()))
                    assert len(server.active_session_ids()) == 2
                await asyncio.sleep(0.05)
                assert len(server.active_session_ids()) == 1
                assert hub_a.tx_grant_valid(dec_a.grant_id)
                assert sid_a[0] in server.active_session_ids()
        finally:
            await server.stop()

    asyncio.run(_run())


def test_revocation_while_idle_blocks_next_terminate():
    async def _run() -> None:
        server = await _start_server()
        uri = f"ws://127.0.0.1:{server.bound_port}/signaling"
        headers = {"Authorization": f"Bearer {_token()}"}
        try:
            async with connect(uri, additional_headers=headers) as ws:
                await ws.send(json.dumps(_hello()))
                _ = await ws.recv()
                grant = SessionLeaseGrant.model_validate(json.loads(await ws.recv()))
                sessions = server.active_session_ids()
                hub = server.hub_for_session(sessions[0])
                assert hub is not None
                principal = hub._admitted
                assert principal is not None
                await asyncio.sleep(0.05)
                server.auth_state.revoke_principal(principal.issuer, principal.subject)
                await ws.send(json.dumps(_tx(grant.lease_token, wire_nonce="nonce_after_revoke_01")))
                raw = json.loads(await asyncio.wait_for(ws.recv(), timeout=2))
                denied = SessionLeaseDenied.model_validate(raw)
                assert denied.error is not None
                assert denied.error.code == "auth.revoked"
        finally:
            await server.stop()

    asyncio.run(_run())
