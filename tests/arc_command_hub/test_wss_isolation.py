"""Lab WSS session isolation evidence (#605 / ADR 0019 §8).

These socket tests prove per-principal teardown, lease boundaries, and scoped
grants on ``LabSignalingServer``. They intentionally **do not** exercise
single-site ``tx.busy`` contention — that belongs to ``SimulatedCorePTTArbiter``
in ``apps/ArcCommand/ClientSDK`` (see ``PTTArbitrationTests``).
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosedError

from arc_command_hub.config import HubSettings
from arc_command_hub.lab_tokens import LAB_AUDIENCE, LAB_ISSUER, lab_jwks, mint_access_token
from arc_command_hub.signaling_wss import LabSignalingServer
from contracts.arc_command_client import LeaseScope, SessionLeaseGrant, TxDecision, TxStatus

FIXTURES = Path(__file__).resolve().parents[1] / "contracts" / "fixtures"
NOW = datetime(2026, 12, 14, 20, 1, 0, tzinfo=timezone.utc)


def _settings(**overrides) -> HubSettings:
    base = dict(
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
        signaling_audience=LAB_AUDIENCE,
    )
    base.update(overrides)
    return HubSettings(**base)


def token(*, subject: str = "operator_gear") -> str:
    return mint_access_token(
        subject=subject,
        scopes=["monitor", "directory.read", "ptt.request"],
        sites=["site_27175", "site_1999"],
        now=NOW,
        audience=LAB_AUDIENCE,
        issuer=LAB_ISSUER,
    )


def hello_payload(**overrides) -> dict:
    payload = json.loads((FIXTURES / "arc_command_client_hello.json").read_text())
    payload.update(overrides)
    return payload


def tx_payload(lease_token: str, **overrides) -> dict:
    payload = json.loads((FIXTURES / "arc_command_tx_request.json").read_text())
    payload["lease_token"] = lease_token
    payload.update(overrides)
    return payload


async def start_ws_server(*, now_fn) -> LabSignalingServer:
    server = LabSignalingServer(
        settings=_settings(),
        host="127.0.0.1",
        port=0,
        path="/signaling",
        transport="ws",
        clear_ws_opt_in=True,
        hub_audience=LAB_AUDIENCE,
        issuer=LAB_ISSUER,
        jwks_json=lab_jwks(),
        _now=now_fn,
    )
    await server.start()
    return server

_MONITOR_ONLY = ["monitor", "directory.read"]
_FULL_PTT = ["monitor", "directory.read", "ptt.request"]


def _hello(**overrides) -> dict:
    return hello_payload(**overrides)


def _tx(lease_token: str, **overrides) -> dict:
    return tx_payload(lease_token, **overrides)


async def _hello_and_grant(ws, *, message_id: str) -> SessionLeaseGrant:
    await ws.send(json.dumps(_hello(header={**_hello()["header"], "message_id": message_id})))
    await ws.recv()
    return SessionLeaseGrant.model_validate(json.loads(await ws.recv()))


def test_isolation_revoke_closes_every_session_for_principal():
    """Revoke fans out to all idle sockets for the principal; other principals stay up."""

    async def _run() -> None:
        server = await start_ws_server(now_fn=lambda: NOW)
        uri = f"ws://127.0.0.1:{server.bound_port}/signaling"
        tok_a = token(subject="operator_a")
        tok_b = token(subject="operator_b")
        try:
            async with connect(uri, additional_headers={"Authorization": f"Bearer {tok_a}"}) as ws_a1:
                grant_a1 = await _hello_and_grant(ws_a1, message_id="iso_a_sess1_hello_00112233")
                await ws_a1.send(json.dumps(_tx(grant_a1.lease_token, wire_nonce="iso_a1_tx_00000001")))
                dec_a1 = TxDecision.model_validate(json.loads(await ws_a1.recv()))
                assert dec_a1.status is TxStatus.GRANTED and dec_a1.grant_id
                sid_a1 = server.active_session_ids()[0]
                hub_a1 = server.hub_for_session(sid_a1)
                assert hub_a1 is not None and hub_a1.tx_grant_valid(dec_a1.grant_id)

                ws_a2 = await connect(uri, additional_headers={"Authorization": f"Bearer {tok_a}"})
                try:
                    await _hello_and_grant(ws_a2, message_id="iso_a_sess2_hello_00112233")
                    assert len(server.active_session_ids()) == 2

                    async with connect(uri, additional_headers={"Authorization": f"Bearer {tok_b}"}) as ws_b:
                        grant_b = await _hello_and_grant(ws_b, message_id="iso_b_sess1_hello_00112233")
                        assert len(server.active_session_ids()) == 3

                        await server.revoke_principal_and_teardown_async(LAB_ISSUER, "operator_a")

                        for ws in (ws_a1, ws_a2):
                            with pytest.raises(ConnectionClosedError) as ei:
                                await asyncio.wait_for(ws.recv(), timeout=2)
                            assert ei.value.rcvd is not None
                            assert ei.value.rcvd.code == 1008
                            assert "revoked" in (ei.value.rcvd.reason or "")

                        await asyncio.sleep(0.05)
                        assert sid_a1 not in server.active_session_ids()
                        assert not hub_a1.tx_grant_valid(dec_a1.grant_id)
                        assert len(server.active_session_ids()) == 1

                        await ws_b.send(json.dumps(_tx(grant_b.lease_token, wire_nonce="iso_b_tx_after_revoke01")))
                        dec_b = TxDecision.model_validate(json.loads(await asyncio.wait_for(ws_b.recv(), timeout=2)))
                        assert dec_b.status is TxStatus.GRANTED
                finally:
                    await ws_a2.close()
        finally:
            await server.stop()

    asyncio.run(_run())


def test_isolation_session_lease_tokens_do_not_cross_connections():
    """Another principal cannot TX with a foreign session lease_token (no grant leak)."""

    async def _run() -> None:
        server = await start_ws_server(now_fn=lambda: NOW)
        uri = f"ws://127.0.0.1:{server.bound_port}/signaling"
        tok_a = token(subject="operator_a")
        tok_b = token(subject="operator_b")
        try:
            async with connect(uri, additional_headers={"Authorization": f"Bearer {tok_a}"}) as ws_a:
                grant_a = await _hello_and_grant(ws_a, message_id="leak_a_hello_0011223344")
                async with connect(uri, additional_headers={"Authorization": f"Bearer {tok_b}"}) as ws_b:
                    await _hello_and_grant(ws_b, message_id="leak_b_hello_0011223344")
                    await ws_b.send(json.dumps(_tx(grant_a.lease_token, wire_nonce="leak_cross_sess_nonce01")))
                    decision = TxDecision.model_validate(json.loads(await asyncio.wait_for(ws_b.recv(), timeout=2)))
                    assert decision.status is TxStatus.DENIED
                    assert decision.error is not None
                    assert decision.error.code == "lease.invalid"
                    assert decision.grant_id is None
        finally:
            await server.stop()

    asyncio.run(_run())


def test_isolation_scoped_grants_denies_ptt_without_jwt_scope():
    """Session lease scopes follow JWT ``mor_arc.scopes`` only (least privilege)."""

    async def _run() -> None:
        server = await start_ws_server(now_fn=lambda: NOW)
        uri = f"ws://127.0.0.1:{server.bound_port}/signaling"
        monitor_tok = mint_access_token(
            subject="monitor_only_op",
            scopes=_MONITOR_ONLY,
            sites=["site_27175"],
            now=NOW,
            audience=LAB_AUDIENCE,
            issuer=LAB_ISSUER,
        )
        full_tok = mint_access_token(
            subject="monitor_only_op",
            scopes=_FULL_PTT,
            sites=["site_27175"],
            now=NOW,
            audience=LAB_AUDIENCE,
            issuer=LAB_ISSUER,
        )
        try:
            async with connect(uri, additional_headers={"Authorization": f"Bearer {monitor_tok}"}) as ws:
                grant = await _hello_and_grant(ws, message_id="scoped_mon_hello_00112233")
                assert LeaseScope.PTT_REQUEST not in grant.scopes
                await ws.send(json.dumps(_tx(grant.lease_token, wire_nonce="scoped_mon_tx_nonce_001")))
                decision = TxDecision.model_validate(json.loads(await ws.recv()))
                assert decision.status is TxStatus.DENIED
                assert decision.error is not None
                assert decision.error.code == "auth.site_scope_denied"

            async with connect(uri, additional_headers={"Authorization": f"Bearer {full_tok}"}) as ws2:
                grant2 = await _hello_and_grant(ws2, message_id="scoped_full_hello_00112233")
                await ws2.send(json.dumps(_tx(grant2.lease_token, wire_nonce="scoped_full_tx_nonce_001")))
                ok = TxDecision.model_validate(json.loads(await ws2.recv()))
                assert ok.status is TxStatus.GRANTED
        finally:
            await server.stop()

    asyncio.run(_run())


def test_isolation_disconnect_clears_tx_without_affecting_other_principal():
    """Disconnect teardown is connection-scoped; unrelated principal TX leases stay valid."""

    async def _run() -> None:
        server = await start_ws_server(now_fn=lambda: NOW)
        uri = f"ws://127.0.0.1:{server.bound_port}/signaling"
        tok_a = token(subject="operator_a")
        tok_b = token(subject="operator_b")
        try:
            ws_a = await connect(uri, additional_headers={"Authorization": f"Bearer {tok_a}"})
            try:
                grant_a = await _hello_and_grant(ws_a, message_id="disc_a_hello_0011223344")
                await ws_a.send(json.dumps(_tx(grant_a.lease_token, wire_nonce="disc_a_tx_nonce_00001")))
                dec_a = TxDecision.model_validate(json.loads(await ws_a.recv()))
                assert dec_a.grant_id
                sid_a = server.active_session_ids()[0]

                async with connect(uri, additional_headers={"Authorization": f"Bearer {tok_b}"}) as ws_b:
                    grant_b = await _hello_and_grant(ws_b, message_id="disc_b_hello_0011223344")
                    await ws_b.send(json.dumps(_tx(grant_b.lease_token, wire_nonce="disc_b_tx_nonce_00001")))
                    dec_b = TxDecision.model_validate(json.loads(await ws_b.recv()))
                    hub_b_sid = server.active_session_ids()[-1]
                    hub_b = server.hub_for_session(hub_b_sid)
                    assert hub_b is not None and dec_b.grant_id and hub_b.tx_grant_valid(dec_b.grant_id)

                    await ws_a.close()
                    await asyncio.sleep(0.05)
                    assert sid_a not in server.active_session_ids()
                    assert hub_b.tx_grant_valid(dec_b.grant_id)
            finally:
                try:
                    await ws_a.close()
                except Exception:  # noqa: BLE001 — already closed after disconnect test
                    pass
        finally:
            await server.stop()

    asyncio.run(_run())