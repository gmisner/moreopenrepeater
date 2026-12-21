"""Socket-level lab signaling tests (#591) — clear WS loopback + networked WSS."""
from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosedError, InvalidStatus

from arc_command_hub.config import HubSettings
from arc_command_hub.lab_tokens import (
    LAB_AUDIENCE,
    LAB_ISSUER,
    lab_jwks,
    load_lab_signing_pem,
    mint_access_token,
    write_lab_issuer_files,
)
from arc_command_hub.signaling_wss import (
    LabSignalingServer,
    client_wss_ssl_context,
    is_loopback_host,
    load_wss_ssl_context,
    validate_signaling_bind,
)
from contracts.arc_command_client import (
    ClientCodec,
    HubWelcome,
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


def _token(
    *,
    now: datetime = NOW,
    ttl_s: float = 300,
    subject: str = "operator_gear",
    private_pem: bytes | None = None,
    audience: str = LAB_AUDIENCE,
    issuer: str = LAB_ISSUER,
) -> str:
    return mint_access_token(
        subject=subject,
        scopes=["monitor", "directory.read", "ptt.request"],
        sites=["site_27175", "site_1999"],
        now=now,
        ttl_s=ttl_s,
        audience=audience,
        issuer=issuer,
        private_pem=private_pem,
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


def _media_negotiate(lease_token: str, **overrides) -> dict:
    offer = {
        "codecs": [ClientCodec.OPUS_NB.value],
        "frame_ms": 20,
        "media_transport": "webrtc.rtp.srtp.opus",
    }
    payload = {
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
        "offer": offer,
    }
    payload.update(overrides)
    if "offer" in overrides and isinstance(overrides["offer"], dict):
        payload["offer"] = {**offer, **overrides["offer"]}
    return payload


def _release(lease_token: str, grant_id: str, **overrides) -> dict:
    return {
        "kind": "tx.release",
        "header": {
            "schema_version": 1,
            "message_id": "txrel00112233445566778899aabbccdd",
            "emitted_at": "2026-12-14T20:01:00Z",
            "boot_id": "sessboot0000000000000000000001",
            "seq": 13,
            "source": {"module": "arc-cmd-client", "version": "0.0.0-draft"},
        },
        "lease_token": lease_token,
        "grant_id": grant_id,
        "wire_nonce": "nonce_release_0001",
        **overrides,
    }


def _make_localhost_tls(tmpdir: Path) -> tuple[Path, Path]:
    tmpdir.mkdir(parents=True, exist_ok=True)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(datetime(2026, 1, 1, tzinfo=timezone.utc))
        .not_valid_after(datetime(2027, 1, 1, tzinfo=timezone.utc))
        .add_extension(
            x509.SubjectAlternativeName(
                [x509.DNSName("localhost"), x509.IPAddress(ipaddress.IPv4Address("127.0.0.1"))]
            ),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    cert_path = tmpdir / "hub.crt"
    key_path = tmpdir / "hub.key"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    return cert_path, key_path


async def _start_ws_server(*, now_fn) -> LabSignalingServer:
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
                jwks_json=lab_jwks(),
            )

        _build()


def test_process_listener_requires_configured_jwks():
    with pytest.raises(ValueError, match="JWKS"):
        LabSignalingServer(
            settings=_settings(signaling_jwks_path=None),
            host="127.0.0.1",
            port=0,
            transport="ws",
            clear_ws_opt_in=True,
            jwks_json=None,
            jwks_path=None,
        )


def test_write_lab_issuer_files_owner_only(tmp_path: Path):
    import stat

    jwks_path, pem_path = write_lab_issuer_files(tmp_path / "private-harness")
    assert jwks_path.is_file()
    assert pem_path.is_file()
    assert (jwks_path.parent.stat().st_mode & 0o777) == 0o700
    assert (pem_path.stat().st_mode & 0o777) == 0o600
    assert stat.S_IMODE(jwks_path.stat().st_mode) == 0o644


def test_write_lab_issuer_files_regenerates_existing_loose_mode(tmp_path: Path):
    """Regeneration must not preserve a previously world-readable PEM mode."""
    import os
    import stat

    harness = tmp_path / "existing-harness"
    harness.mkdir(mode=0o755)
    pem = harness / "lab_issuer.pem"
    pem.write_bytes(b"-----BEGIN PLACEHOLDER-----\nold\n")
    os.chmod(pem, 0o644)
    assert (pem.stat().st_mode & 0o777) == 0o644

    jwks_path, pem_path = write_lab_issuer_files(harness)
    assert jwks_path.parent == harness
    assert (harness.stat().st_mode & 0o777) == 0o700
    assert (pem_path.stat().st_mode & 0o777) == 0o600
    assert b"BEGIN PRIVATE KEY" in pem_path.read_bytes()
    assert b"PLACEHOLDER" not in pem_path.read_bytes()
    assert stat.S_IMODE(jwks_path.stat().st_mode) == 0o644


def test_rejected_admission_without_bearer():
    async def _run() -> None:
        server = await _start_ws_server(now_fn=lambda: NOW)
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
        server = await _start_ws_server(now_fn=lambda: NOW)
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


def test_socket_level_media_negotiate_after_lease():
    async def _run() -> None:
        server = await _start_ws_server(now_fn=lambda: NOW)
        uri = f"ws://127.0.0.1:{server.bound_port}/signaling"
        headers = {"Authorization": f"Bearer {_token()}"}
        try:
            async with connect(uri, additional_headers=headers) as ws:
                await ws.send(json.dumps(_hello()))
                welcome = HubWelcome.model_validate(json.loads(await asyncio.wait_for(ws.recv(), timeout=2)))
                assert "webrtc.media.stub" in welcome.capabilities
                grant = SessionLeaseGrant.model_validate(json.loads(await asyncio.wait_for(ws.recv(), timeout=2)))
                await ws.send(json.dumps(_media_negotiate(grant.lease_token)))
                answer = MediaNegotiateAnswer.model_validate(
                    json.loads(await asyncio.wait_for(ws.recv(), timeout=2))
                )
                assert answer.header.request_id == "medianeg00112233445566778899ab"
                assert answer.profile.codec is ClientCodec.OPUS_NB
                sessions = server.active_session_ids()
                hub = server.hub_for_session(sessions[0])
                assert hub is not None
                assert not hub.tx_grant_valid("nonexistent-grant")
        finally:
            await server.stop()

    asyncio.run(_run())


def test_socket_level_media_negotiate_rejects_quic_reserved():
    async def _run() -> None:
        server = await _start_ws_server(now_fn=lambda: NOW)
        uri = f"ws://127.0.0.1:{server.bound_port}/signaling"
        headers = {"Authorization": f"Bearer {_token()}"}
        try:
            async with connect(uri, additional_headers=headers) as ws:
                await ws.send(json.dumps(_hello()))
                _ = await ws.recv()
                grant = SessionLeaseGrant.model_validate(json.loads(await ws.recv()))
                await ws.send(
                    json.dumps(
                        _media_negotiate(
                            grant.lease_token,
                            offer={"codecs": [ClientCodec.OPUS_NB.value], "media_transport": "quic.reserved"},
                        )
                    )
                )
                denied = SessionLeaseDenied.model_validate(json.loads(await asyncio.wait_for(ws.recv(), timeout=2)))
                assert denied.error.code == "media.transport_rejected"
        finally:
            await server.stop()

    asyncio.run(_run())


def test_hello_lease_and_ptt_over_socket():
    async def _run() -> None:
        server = await _start_ws_server(now_fn=lambda: NOW)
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


def test_socket_level_tx_release_clears_grant():
    async def _run() -> None:
        server = await _start_ws_server(now_fn=lambda: NOW)
        uri = f"ws://127.0.0.1:{server.bound_port}/signaling"
        headers = {"Authorization": f"Bearer {_token()}"}
        try:
            async with connect(uri, additional_headers=headers) as ws:
                await ws.send(json.dumps(_hello()))
                _ = await ws.recv()
                grant = SessionLeaseGrant.model_validate(json.loads(await ws.recv()))
                await ws.send(json.dumps(_tx(grant.lease_token)))
                decision = TxDecision.model_validate(json.loads(await ws.recv()))
                assert decision.grant_id
                session_id = server.active_session_ids()[0]
                hub = server.hub_for_session(session_id)
                assert hub is not None and hub.tx_grant_valid(decision.grant_id)
                await ws.send(json.dumps(_release(grant.lease_token, decision.grant_id)))
                await asyncio.sleep(0.1)
                assert not hub.tx_grant_valid(decision.grant_id)
        finally:
            await server.stop()

    asyncio.run(_run())


def test_close_clears_leases_even_when_idle():
    async def _run() -> None:
        server = await _start_ws_server(now_fn=lambda: NOW)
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
        server = await _start_ws_server(now_fn=lambda: NOW)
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
        server = await _start_ws_server(now_fn=lambda: NOW)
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


def test_revocation_while_idle_closes_without_followup_frame():
    """ADR 0019 §8: idle revoke tears down socket; unrelated principal stays."""

    async def _run() -> None:
        server = await _start_ws_server(now_fn=lambda: NOW)
        uri = f"ws://127.0.0.1:{server.bound_port}/signaling"
        tok_a = _token(subject="operator_a")
        tok_b = _token(subject="operator_b")
        try:
            async with connect(uri, additional_headers={"Authorization": f"Bearer {tok_a}"}) as ws_a:
                await ws_a.send(json.dumps(_hello()))
                _ = await ws_a.recv()
                grant_a = SessionLeaseGrant.model_validate(json.loads(await ws_a.recv()))
                await ws_a.send(json.dumps(_tx(grant_a.lease_token, wire_nonce="nonce_idle_rev_a01")))
                dec_a = TxDecision.model_validate(json.loads(await ws_a.recv()))
                sid_a = server.active_session_ids()[0]
                hub_a = server.hub_for_session(sid_a)
                assert hub_a is not None and dec_a.grant_id and hub_a.tx_grant_valid(dec_a.grant_id)

                async with connect(uri, additional_headers={"Authorization": f"Bearer {tok_b}"}) as ws_b:
                    await ws_b.send(
                        json.dumps(
                            _hello(header={**_hello()["header"], "message_id": "hello_operator_b_0011223344"})
                        )
                    )
                    _ = await ws_b.recv()
                    grant_b = SessionLeaseGrant.model_validate(json.loads(await ws_b.recv()))
                    assert len(server.active_session_ids()) == 2

                    await server.revoke_principal_and_teardown_async(LAB_ISSUER, "operator_a")
                    with pytest.raises(ConnectionClosedError) as ei:
                        await asyncio.wait_for(ws_a.recv(), timeout=2)
                    assert ei.value.rcvd is not None
                    assert ei.value.rcvd.code == 1008
                    assert "revoked" in (ei.value.rcvd.reason or "")
                    await asyncio.sleep(0.05)
                    assert sid_a not in server.active_session_ids()
                    assert server.hub_for_session(sid_a) is None

                    # Unrelated principal remains connected; can still TX.
                    await ws_b.send(json.dumps(_tx(grant_b.lease_token, wire_nonce="nonce_idle_rev_b01")))
                    dec_b = TxDecision.model_validate(json.loads(await asyncio.wait_for(ws_b.recv(), timeout=2)))
                    assert dec_b.status is TxStatus.GRANTED
                    assert len(server.active_session_ids()) == 1
        finally:
            await server.stop()

    asyncio.run(_run())


def test_token_expiry_while_idle_closes_without_followup_frame():
    async def _run() -> None:
        clock = [NOW]

        def _now() -> datetime:
            return clock[0]

        server = await _start_ws_server(now_fn=_now)
        uri = f"ws://127.0.0.1:{server.bound_port}/signaling"
        headers = {"Authorization": f"Bearer {_token(ttl_s=60)}"}
        try:
            async with connect(uri, additional_headers=headers) as ws:
                await ws.send(json.dumps(_hello()))
                _ = await ws.recv()
                grant = SessionLeaseGrant.model_validate(json.loads(await ws.recv()))
                await ws.send(json.dumps(_tx(grant.lease_token)))
                decision = TxDecision.model_validate(json.loads(await ws.recv()))
                sid = server.active_session_ids()[0]
                assert decision.grant_id
                clock[0] = NOW + timedelta(seconds=120)
                with pytest.raises(ConnectionClosedError) as ei:
                    await asyncio.wait_for(ws.recv(), timeout=2)
                assert ei.value.rcvd is not None
                assert ei.value.rcvd.code == 1008
                assert "expired" in (ei.value.rcvd.reason or "")
                await asyncio.sleep(0.05)
                assert sid not in server.active_session_ids()
        finally:
            await server.stop()

    asyncio.run(_run())


def test_malformed_frame_closes_without_echoing_secrets(caplog):
    async def _run() -> None:
        server = await _start_ws_server(now_fn=lambda: NOW)
        uri = f"ws://127.0.0.1:{server.bound_port}/signaling"
        secret = "super-secret-bearer-SHOULD-NOT-LEAK"
        headers = {"Authorization": f"Bearer {_token()}"}
        try:
            with caplog.at_level(logging.INFO, logger="moreopenrepeater.arc_command_hub.signaling"):
                async with connect(uri, additional_headers=headers) as ws:
                    await ws.send(json.dumps(_hello()))
                    _ = await ws.recv()
                    _ = await ws.recv()
                    bad_kind = "not.a.real.kind"
                    await ws.send(
                        json.dumps(
                            {
                                "kind": bad_kind,
                                "Authorization": f"Bearer {secret}",
                                "password": secret,
                            }
                        )
                    )
                    with pytest.raises(ConnectionClosedError) as ei:
                        await asyncio.wait_for(ws.recv(), timeout=2)
                    assert ei.value.rcvd is not None
                    assert ei.value.rcvd.code == 1003
                    # Close reason must stay generic — no client secret material.
                    reason = ei.value.rcvd.reason or ""
                    assert secret not in reason
                    assert "password" not in reason.lower()
                    assert bad_kind not in reason
            joined = "\n".join(r.getMessage() for r in caplog.records)
            assert secret not in joined
            assert "Bearer super-secret" not in joined
            assert "not.a.real.kind" not in joined
            assert "kind=unsupported" in joined
        finally:
            await server.stop()

    asyncio.run(_run())


def test_invalid_json_closes_with_stable_code():
    async def _run() -> None:
        server = await _start_ws_server(now_fn=lambda: NOW)
        uri = f"ws://127.0.0.1:{server.bound_port}/signaling"
        headers = {"Authorization": f"Bearer {_token()}"}
        try:
            async with connect(uri, additional_headers=headers) as ws:
                await ws.send(json.dumps(_hello()))
                _ = await ws.recv()
                _ = await ws.recv()
                await ws.send("{not-json")
                with pytest.raises(ConnectionClosedError) as ei:
                    await asyncio.wait_for(ws.recv(), timeout=2)
                assert ei.value.rcvd is not None
                assert ei.value.rcvd.code == 1003
        finally:
            await server.stop()

    asyncio.run(_run())


def test_wss_independent_client_with_configured_jwks(tmp_path: Path):
    """Separate-process style: Hub loads JWKS file; client verifies hostname + cert."""

    async def _run() -> None:
        jwks_path, pem_path = write_lab_issuer_files(tmp_path / "issuer")
        cert_path, key_path = _make_localhost_tls(tmp_path / "tls")
        pem = load_lab_signing_pem(pem_path)
        ssl_server = load_wss_ssl_context(certfile=str(cert_path), keyfile=str(key_path))
        ssl_client = client_wss_ssl_context(ca_certs=str(cert_path))
        settings = _settings(
            signaling_transport="wss",
            signaling_clear_ws_opt_in=False,
            signaling_jwks_path=str(jwks_path),
            signaling_audience=LAB_AUDIENCE,
            oidc_issuer=LAB_ISSUER,
            signaling_tls_certfile=str(cert_path),
            signaling_tls_keyfile=str(key_path),
        )
        server = LabSignalingServer(
            settings=settings,
            host="127.0.0.1",
            port=0,
            path="/signaling",
            transport="wss",
            clear_ws_opt_in=False,
            ssl_context=ssl_server,
            hub_audience=LAB_AUDIENCE,
            issuer=LAB_ISSUER,
            jwks_path=str(jwks_path),
            _now=lambda: NOW,
        )
        await server.start()
        # Use localhost for hostname verification (SAN includes localhost + 127.0.0.1).
        uri = f"wss://localhost:{server.bound_port}/signaling"
        token = _token(private_pem=pem)
        try:
            async with connect(
                uri,
                additional_headers={"Authorization": f"Bearer {token}"},
                ssl=ssl_client,
            ) as ws:
                await ws.send(json.dumps(_hello()))
                welcome = HubWelcome.model_validate(json.loads(await asyncio.wait_for(ws.recv(), timeout=2)))
                grant = SessionLeaseGrant.model_validate(json.loads(await asyncio.wait_for(ws.recv(), timeout=2)))
                assert welcome.hub_id == "hub_dispatch_1"
                await ws.send(json.dumps(_tx(grant.lease_token)))
                decision = TxDecision.model_validate(json.loads(await asyncio.wait_for(ws.recv(), timeout=2)))
                assert decision.status is TxStatus.GRANTED
        finally:
            await server.stop()

    asyncio.run(_run())
