"""Background lab Hub for ClientSDK WSS transport smoke tests (#597)."""
from __future__ import annotations

import asyncio
import json
import os
import signal
from datetime import datetime, timezone
from pathlib import Path

from arc_command_hub.config import HubSettings
from arc_command_hub.lab_tokens import LAB_AUDIENCE, LAB_ISSUER, lab_jwks, mint_access_token
from arc_command_hub.signaling_wss import LabSignalingServer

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


def _token() -> str:
    return mint_access_token(
        subject="operator_gear",
        scopes=["monitor", "directory.read", "ptt.request"],
        sites=["site_27175", "site_1999"],
        now=NOW,
        ttl_s=300,
        audience=LAB_AUDIENCE,
        issuer=LAB_ISSUER,
    )


async def _start_ws_server() -> LabSignalingServer:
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


async def _serve() -> None:
    server = await _start_ws_server()
    port = server.bound_port
    payload = {
        "hubBaseURL": f"http://127.0.0.1:{port}",
        "signalingURL": f"ws://127.0.0.1:{port}/signaling",
        "accessToken": _token(),
        "hubID": "hub_dispatch_1",
        "oidcIssuer": LAB_ISSUER,
        "contractNow": NOW.isoformat().replace("+00:00", "Z"),
    }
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
        await server.stop()


if __name__ == "__main__":
    asyncio.run(_serve())