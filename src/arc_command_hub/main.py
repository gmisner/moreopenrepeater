"""Run the ARC Command Hub sidecar: ``python -m arc_command_hub`` (#543 / #591).

Lab / isolated deployment only. The repeater core does not import or depend
on this process. Management HTTP stays on stdlib ``ModuleHttpServer``.
Optional lab signaling (#591) terminates ARC Command v0.1 JSON over WSS
(or opt-in loopback clear WS for tests) into ``CommandHub.terminate()`` —
never via FastAPI.
"""
from __future__ import annotations

import logging
import signal
import sys
import time
from typing import Any, Optional

from .config import settings_from_env
from .management import ManagementServer
from .mock_sites import MockSiteDirectory

_logger = logging.getLogger("moreopenrepeater.arc_command_hub")


def _maybe_start_signaling(settings: Any) -> tuple[Any, Any] | None:
    if not settings.signaling_enabled:
        return None
    from .signaling_wss import load_wss_ssl_context, run_signaling_thread

    if not settings.signaling_jwks_path:
        _logger.error(
            "signaling requires MOREOPENREPEATER_ARC_COMMAND_HUB_JWKS_PATH "
            "(file-backed JWKS only for this lab slice) plus OIDC issuer/audience; not starting"
        )
        return None
    ssl_ctx = None
    if settings.signaling_transport == "wss":
        if not settings.signaling_tls_certfile or not settings.signaling_tls_keyfile:
            _logger.error(
                "signaling transport=wss requires "
                "MOREOPENREPEATER_ARC_COMMAND_HUB_SIGNALING_TLS_CERT and _KEY; not starting"
            )
            return None
        ssl_ctx = load_wss_ssl_context(
            certfile=settings.signaling_tls_certfile,
            keyfile=settings.signaling_tls_keyfile,
            ca_certs=settings.signaling_tls_ca_certs,
        )
    try:
        server, handle = run_signaling_thread(
            settings,
            host=settings.signaling_host,
            port=settings.signaling_port,
            path=settings.signaling_path,
            transport=settings.signaling_transport,
            clear_ws_opt_in=settings.signaling_clear_ws_opt_in,
            ssl_context=ssl_ctx,
        )
    except ValueError as exc:
        _logger.error("signaling not started: %s", exc)
        return None
    _logger.info(
        "lab signaling %s://%s:%s%s issuer=%s audience=%s",
        settings.signaling_transport,
        settings.signaling_host,
        server.bound_port,
        settings.signaling_path,
        settings.oidc_issuer,
        settings.signaling_audience,
    )
    return server, handle


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    settings = settings_from_env()
    signaling_port_holder: list[int | None] = [None]

    def _signaling_port() -> int | None:
        return signaling_port_holder[0]

    mgmt = ManagementServer(
        host=settings.management_host,
        port=settings.management_port,
        hub_id=settings.hub_id,
        settings=settings,
        signaling_bound_port=_signaling_port,
    )
    mgmt.start()
    _logger.info(
        "ARC Command Hub listening on %s:%s hub_id=%s sites=%s",
        settings.management_host,
        mgmt.bound_port,
        settings.hub_id,
        ",".join(settings.site_ids),
    )
    MockSiteDirectory(settings.site_ids)
    signaling = _maybe_start_signaling(settings)
    if signaling is not None:
        signaling_port_holder[0] = signaling[0].bound_port
    shutdown: Optional[signal.Signals] = None

    def _on_signal(signum: int, _frame: object) -> None:
        nonlocal shutdown
        shutdown = signal.Signals(signum)

    signal.signal(signal.SIGINT, _on_signal)
    signal.signal(signal.SIGTERM, _on_signal)
    while shutdown is None:
        time.sleep(0.25)
    _logger.info("shutting down (%s)", shutdown.name)
    if signaling is not None:
        from .signaling_wss import stop_signaling_thread

        signaling_port_holder[0] = None
        stop_signaling_thread(signaling[0], signaling[1])
    mgmt.stop()
    sys.exit(0)


if __name__ == "__main__":
    main()
