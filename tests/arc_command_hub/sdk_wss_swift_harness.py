"""Background lab Hub for ClientSDK WSS transport smoke tests (#597).

Publishes one JSON document with:
- clear loopback WS (synthetic credential path)
- verified WSS on 127.0.0.1 with PEM pin for the SDK transport
"""
from __future__ import annotations

import asyncio
import json
import os
import signal
import ssl
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import ipaddress
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from websockets.asyncio.client import connect

from arc_command_hub.config import HubSettings
from arc_command_hub.lab_tokens import LAB_AUDIENCE, LAB_ISSUER, lab_jwks, mint_access_token
from arc_command_hub.signaling_wss import LabSignalingServer, load_wss_ssl_context

NOW = datetime(2026, 12, 14, 20, 1, 0, tzinfo=timezone.utc)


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
        signaling_audience=LAB_AUDIENCE,
    )


def _token(
    *,
    scopes: list[str] | None = None,
    sites: list[str] | None = None,
    jti_suffix: str = "",
) -> str:
    base_jti = f"lab-operator_gear-{int(NOW.timestamp())}{jti_suffix}"
    return mint_access_token(
        subject="operator_gear",
        scopes=scopes or ["monitor", "directory.read", "ptt.request"],
        sites=sites if sites is not None else ["site_27175", "site_1999"],
        now=NOW,
        ttl_s=300,
        audience=LAB_AUDIENCE,
        issuer=LAB_ISSUER,
        extra_claims={"jti": base_jti},
    )


def _make_localhost_tls(directory: Path, *, include_loopback_ip: bool = True) -> tuple[Path, Path]:
    directory.mkdir(parents=True, exist_ok=True)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    sans: list[x509.GeneralName] = [x509.DNSName("localhost")]
    if include_loopback_ip:
        sans.append(x509.IPAddress(ipaddress.IPv4Address("127.0.0.1")))
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(datetime(2026, 1, 1, tzinfo=timezone.utc))
        .not_valid_after(datetime(2027, 1, 1, tzinfo=timezone.utc))
        .add_extension(
            x509.SubjectAlternativeName(sans),
            critical=False,
        )
        .add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),
            critical=False,
        )
        .add_extension(
            x509.BasicConstraints(ca=False, path_length=None),
            critical=True,
        )
        .sign(key, hashes.SHA256())
    )
    cert_path = directory / "hub.crt"
    key_path = directory / "hub.key"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    return cert_path, key_path


async def _start_clear_ws_server() -> LabSignalingServer:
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
        _now=lambda: NOW,
    )
    await server.start()
    return server


async def _start_wss_server(*, cert_path: Path, key_path: Path) -> LabSignalingServer:
    ssl_context = load_wss_ssl_context(certfile=str(cert_path), keyfile=str(key_path))
    server = LabSignalingServer(
        settings=_settings(),
        host="127.0.0.1",
        port=0,
        path="/signaling",
        transport="wss",
        clear_ws_opt_in=False,
        ssl_context=ssl_context,
        hub_audience=LAB_AUDIENCE,
        issuer=LAB_ISSUER,
        jwks_json=lab_jwks(),
        _now=lambda: NOW,
    )
    await server.start()
    return server


async def _wait_signaling_lane_ready(
    signaling_url: str,
    token: str,
    *,
    ssl_context=None,
) -> None:
    headers = {"Authorization": f"Bearer {token}"}
    for _ in range(80):
        try:
            async with connect(
                signaling_url,
                additional_headers=headers,
                ssl=ssl_context,
                open_timeout=2,
            ):
                return
        except Exception:
            await asyncio.sleep(0.05)
    raise RuntimeError(f"lab Hub harness lane not ready: {signaling_url}")


async def _serve() -> None:
    tls_dir = Path(os.environ.get("MOR_ARC_HARNESS_TLS_DIR", tempfile.mkdtemp(prefix="mor-arc-harness-")))
    cert_path, key_path = _make_localhost_tls(tls_dir)
    wrong_tls_dir = tls_dir / "wrong"
    wrong_cert_path, _wrong_key_path = _make_localhost_tls(wrong_tls_dir)
    host_only_dir = tls_dir / "host-only"
    host_only_cert_path, host_only_key_path = _make_localhost_tls(host_only_dir, include_loopback_ip=False)
    clear_server = await _start_clear_ws_server()
    wss_server = await _start_wss_server(cert_path=cert_path, key_path=key_path)
    wss_host_mismatch_server = await _start_wss_server(cert_path=host_only_cert_path, key_path=host_only_key_path)
    clear_port = clear_server.bound_port
    wss_port = wss_server.bound_port
    wss_host_mismatch_port = wss_host_mismatch_server.bound_port
    cert_pem = cert_path.read_text(encoding="utf-8")
    wrong_cert_pem = wrong_cert_path.read_text(encoding="utf-8")
    host_only_cert_pem = host_only_cert_path.read_text(encoding="utf-8")
    access_token = _token()
    payload = {
        "accessToken": access_token,
        "pttDeniedAccessToken": mint_access_token(
            subject="operator_gear_ptt_deny",
            scopes=["monitor", "directory.read"],
            sites=["site_27175", "site_1999"],
            now=NOW,
            ttl_s=300,
            audience=LAB_AUDIENCE,
            issuer=LAB_ISSUER,
            extra_claims={"jti": f"lab-operator_gear_ptt_deny-{int(NOW.timestamp())}"},
        ),
        "hubID": "hub_dispatch_1",
        "oidcIssuer": LAB_ISSUER,
        "resourceAudience": LAB_AUDIENCE,
        "contractNow": NOW.isoformat().replace("+00:00", "Z"),
        "clearLoopback": {
            "hubBaseURL": f"http://127.0.0.1:{clear_port}",
            "signalingURL": f"ws://127.0.0.1:{clear_port}/signaling",
        },
        "verifiedWss": {
            "hubBaseURL": f"https://127.0.0.1:{wss_port}",
            "signalingURL": f"wss://127.0.0.1:{wss_port}/signaling",
            "hubCertificatePem": cert_pem,
            "wrongHubCertificatePem": wrong_cert_pem,
        },
        "verifiedWssHostnameMismatch": {
            "hubBaseURL": f"https://127.0.0.1:{wss_host_mismatch_port}",
            "signalingURL": f"wss://127.0.0.1:{wss_host_mismatch_port}/signaling",
            "hubCertificatePem": host_only_cert_pem,
        },
    }
    wss_probe_ssl = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    wss_probe_ssl.check_hostname = False
    wss_probe_ssl.verify_mode = ssl.CERT_NONE
    await _wait_signaling_lane_ready(
        payload["clearLoopback"]["signalingURL"],
        access_token,
    )
    await _wait_signaling_lane_ready(
        payload["verifiedWss"]["signalingURL"],
        access_token,
        ssl_context=wss_probe_ssl,
    )
    await _wait_signaling_lane_ready(
        payload["verifiedWssHostnameMismatch"]["signalingURL"],
        access_token,
        ssl_context=wss_probe_ssl,
    )
    out = Path(os.environ.get("MOR_ARC_HARNESS_OUT", "/tmp/mor-arc-wss-harness.json"))
    out.write_text(json.dumps(payload), encoding="utf-8")
    stop = asyncio.Event()

    def _handle(*_args: object) -> None:
        stop.set()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, _handle)
    try:
        await stop.wait()
    finally:
        await clear_server.stop()
        await wss_server.stop()
        await wss_host_mismatch_server.stop()


if __name__ == "__main__":
    asyncio.run(_serve())