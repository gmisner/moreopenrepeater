"""Run the ARC Command Hub sidecar: ``python -m arc_command_hub`` (#543).

Lab / isolated deployment only. The repeater core does not import or depend
on this process. Signaling in this scaffold is in-process via ``CommandHub``;
a future WSS listener will call the same terminator without FastAPI.
"""
from __future__ import annotations

import logging
import signal
import sys
import time
from typing import Optional

from .config import settings_from_env
from .management import ManagementServer
from .mock_sites import MockSiteDirectory

_logger = logging.getLogger("moreopenrepeater.arc_command_hub")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    settings = settings_from_env()
    mgmt = ManagementServer(host=settings.management_host, port=settings.management_port, hub_id=settings.hub_id)
    mgmt.start()
    _logger.info(
        "ARC Command Hub scaffold listening on %s:%s hub_id=%s sites=%s",
        settings.management_host,
        mgmt.bound_port,
        settings.hub_id,
        ",".join(settings.site_ids),
    )
    MockSiteDirectory(settings.site_ids)
    shutdown: Optional[signal.Signals] = None

    def _on_signal(signum: int, _frame: object) -> None:
        nonlocal shutdown
        shutdown = signal.Signals(signum)

    signal.signal(signal.SIGINT, _on_signal)
    signal.signal(signal.SIGTERM, _on_signal)
    while shutdown is None:
        time.sleep(0.25)
    _logger.info("shutting down (%s)", shutdown.name)
    mgmt.stop()
    sys.exit(0)


if __name__ == "__main__":
    main()