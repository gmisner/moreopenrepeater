"""AllStar, EchoLink, DMR, node links, GPIO outputs, and link-radio / monitor."""
from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime
from typing import Awaitable, Sequence

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi import Path as UrlPath

from ..split import settled
from ..allstar_import import AllStarImporter, ImportRefused, NeedsConfirm, NotFound
from ..allstar_node import AllStarNode, AllStarSetupError
from ..arc_module import ArcModule, ArcModuleError
from ..autopatch import Autopatch
from ..dmr import DmrBridge, DmrSettings, DmrSetupError
from ..echolink import EchoLink, EchoLinkSettings
from ..gpio import GpioControl, GpioError
from ..link_radio import LinkRadio
from ..link_schedule import LinkScheduler
from ..links import LinkControl, LinkError
from ..models import (
    AllStarIdentityRequest,
    AllStarNodeRequest,
    AllStarStatusResponse,
    DmrRequest,
    DmrStatusResponse,
    DmrTalkgroupRequest,
    EchoLinkRequest,
    EchoLinkStatusResponse,
    GpioOutputRequest,
    GpioStatusResponse,
    LinkConnectRequest,
    LinkEventsResponse,
    LinkRadioStatus,
    LinksResponse,
    MonitorReceiverStatus,
)
from ..models.allstar_import import AllStarImportPreview, AllStarImportRequest, AllStarImportResult
from ..monitor_receiver import MonitorReceiverService
from ..remote_base import RemoteBase
from ..service.core_handle import ApiCoreHandle
from ..tx_fan import TxFan

_logger = logging.getLogger("moreopenrepeater.routes.linking")


def register(
    app: FastAPI,
    *,
    service: ApiCoreHandle,
    autopatch: Autopatch,
    allstar_node: AllStarNode,
    arc: ArcModule,
    dmr: DmrBridge,
    links: LinkControl,
    link_scheduler: LinkScheduler,
    gpio: GpioControl,
    tx_fan: TxFan,
    monitor_receiver: MonitorReceiverService,
    link_radio: LinkRadio,
    remote_base: RemoteBase,
    auth_dependencies: Sequence,
    admin_dependencies: Sequence,
    transmit_dependencies: Sequence,
) -> None:
    def no_call_in_progress() -> None:
        if autopatch.status()["call"] is not None:  # the status is the same in-process and from the core
            raise HTTPException(status_code=409, detail="Hang up the call first.")

    async def change_allstar(change: Awaitable[dict]) -> dict:
        try:
            return await change
        except AllStarSetupError as error:
            _logger.warning("AllStar setup error: %s", str(error))
            raise HTTPException(status_code=502, detail=str(error))

    @app.get("/api/arc", dependencies=auth_dependencies)
    async def get_arc() -> dict:
        """Arc module status (ADR 0011). Disabled by default; GMRS refuses voice link."""
        return arc.status()

    @app.get("/api/arc/meshtastic", dependencies=auth_dependencies)
    async def get_arc_meshtastic() -> dict:
        """Meshtastic telemetry bridge status (phase 2: optional TCP/serial client)."""
        return arc.meshtastic_status()

    @app.post("/api/arc/spike-loopback", dependencies=admin_dependencies)
    async def post_arc_spike_loopback() -> dict:
        """Run the localhost LAN spike once when arc_enabled + arc_spike_loopback."""
        try:
            result = await asyncio.to_thread(arc.run_spike_loopback)
        except ArcModuleError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        return {"result": result}

    @app.get("/api/allstar", response_model=AllStarStatusResponse, dependencies=auth_dependencies)
    async def get_allstar() -> dict:
        return await allstar_node.status()

    @app.put("/api/allstar", response_model=AllStarStatusResponse, dependencies=admin_dependencies)
    async def put_allstar(body: AllStarNodeRequest, request: Request) -> dict:
        no_call_in_progress()
        request.state.audit_detail = f"node {body.node}"
        return await change_allstar(allstar_node.use(body.node))

    @app.put("/api/allstar/identity", response_model=AllStarStatusResponse, dependencies=admin_dependencies)
    async def put_allstar_identity(body: AllStarIdentityRequest, request: Request) -> dict:
        no_call_in_progress()
        request.state.audit_detail = f"node {body.from_node} -> {body.node}" + (", new password" if body.password else "")
        return await change_allstar(
            allstar_node.configure_identity(
                body.from_node,
                body.node,
                body.callsign,
                password=body.password or None,
            )
        )

    @app.delete("/api/allstar", response_model=AllStarStatusResponse, dependencies=admin_dependencies)
    async def delete_allstar() -> dict:
        no_call_in_progress()
        return await change_allstar(allstar_node.release())

    # Importing an existing node's configuration (docs/allstar.md). Admin only, for the preview too: it names files on
    # the host and says why one can't be read. Nothing in either direction carries a password.
    importer = AllStarImporter.from_env(allstar_node, os.environ)

    @app.get("/api/allstar/import", response_model=AllStarImportPreview, dependencies=admin_dependencies)
    async def get_allstar_import() -> dict:
        return await importer.preview()

    @app.post("/api/allstar/import", response_model=AllStarImportResult, dependencies=admin_dependencies)
    async def post_allstar_import(body: AllStarImportRequest, request: Request) -> dict:
        no_call_in_progress()
        request.state.audit_detail = f"import node {body.node}" + (", replacing" if body.replace else "")
        try:
            return await importer.apply(body.node, replace=body.replace, callsign=body.callsign or None)
        except NotFound as error:
            raise HTTPException(status_code=404, detail=str(error))
        except NeedsConfirm as error:
            raise HTTPException(status_code=409, detail=str(error))
        except ImportRefused as error:
            raise HTTPException(status_code=422, detail=str(error))
        except AllStarSetupError as error:
            _logger.warning("AllStar import error: %s", str(error))
            raise HTTPException(status_code=502, detail=str(error))

    echolink = EchoLink(allstar_node)

    @app.get("/api/allstar/echolink", response_model=EchoLinkStatusResponse, dependencies=auth_dependencies)
    async def get_echolink() -> dict:
        return await echolink.status()

    @app.put("/api/allstar/echolink", response_model=EchoLinkStatusResponse, dependencies=admin_dependencies)
    async def put_echolink(body: EchoLinkRequest, request: Request) -> dict:
        no_call_in_progress()
        request.state.audit_detail = f"{body.callsign}, node {body.node_number}" + (", new password" if body.password else "")
        settings = EchoLinkSettings(**{**body.model_dump(), "password": body.password or None})
        return await change_allstar(echolink.save(settings))

    @app.delete("/api/allstar/echolink", response_model=EchoLinkStatusResponse, dependencies=admin_dependencies)
    async def delete_echolink() -> dict:
        no_call_in_progress()
        return await change_allstar(echolink.disable())

    async def change_dmr(change: Awaitable[dict]) -> dict:
        try:
            return await change
        except DmrSetupError as error:
            raise HTTPException(status_code=502, detail=str(error))

    @app.get("/api/dmr", response_model=DmrStatusResponse, dependencies=auth_dependencies)
    async def get_dmr() -> dict:
        return await dmr.status()

    @app.put("/api/dmr", response_model=DmrStatusResponse, dependencies=admin_dependencies)
    async def put_dmr(body: DmrRequest, request: Request) -> dict:
        no_call_in_progress()
        request.state.audit_detail = f"{body.callsign}, id {body.dmr_id}, TG {body.talkgroup}" + (
            ", new password" if body.password else ""
        )
        settings = DmrSettings(**{**body.model_dump(), "password": body.password or None})
        return await change_dmr(dmr.save(settings))

    @app.delete("/api/dmr", response_model=DmrStatusResponse, dependencies=admin_dependencies)
    async def delete_dmr() -> dict:
        no_call_in_progress()
        return await change_dmr(dmr.disable())

    @app.post("/api/dmr/install", response_model=DmrStatusResponse, dependencies=admin_dependencies)
    async def post_dmr_install(request: Request) -> dict:
        no_call_in_progress()
        request.state.audit_detail = "install DVSwitch"
        try:
            return await dmr.request_install()
        except DmrSetupError as error:
            detail = str(error)
            code = 409 if "already" in detail.lower() else 502
            raise HTTPException(status_code=code, detail=detail) from error

    @app.post("/api/dmr/talkgroup", response_model=DmrStatusResponse, dependencies=transmit_dependencies)
    async def post_dmr_talkgroup(body: DmrTalkgroupRequest, request: Request) -> dict:
        no_call_in_progress()
        request.state.audit_detail = f"TG {body.talkgroup}" + (f" slot {body.slot}" if body.slot is not None else "")
        return await change_dmr(dmr.select_talkgroup(body.talkgroup, body.slot))

    async def links_status() -> dict:
        status = await links.status()
        for row in status["links"]:
            row["until"] = link_scheduler.until(row["node"])
        status["schedules"] = link_scheduler.status(service.wall_now())
        return status

    async def change_links(action) -> dict:
        try:
            await action
        except LinkError as error:
            raise HTTPException(status_code=409, detail=str(error))
        return await links_status()

    @app.get("/api/links", response_model=LinksResponse, dependencies=auth_dependencies)
    async def get_links() -> dict:
        return await links_status()

    @app.get("/api/links/events", response_model=LinkEventsResponse, dependencies=auth_dependencies)
    async def get_link_events(limit: int = Query(default=40, ge=1, le=100)) -> dict:
        events = await links.recent_events(limit)
        return {
            "events": [
                {**event, "at": datetime.fromtimestamp(event["at"])}
                for event in events
            ]
        }

    @app.post("/api/links", response_model=LinksResponse, dependencies=transmit_dependencies)
    async def post_link(body: LinkConnectRequest, request: Request) -> dict:
        request.state.audit_detail = f"node {body.node}" + (" (monitor)" if body.monitor else "")
        return await change_links(links.connect(body.node, body.monitor))

    @app.delete("/api/links", response_model=LinksResponse, dependencies=transmit_dependencies)
    async def delete_links() -> dict:
        return await change_links(links.disconnect_all())

    @app.delete("/api/links/{node}", response_model=LinksResponse, dependencies=transmit_dependencies)
    async def delete_link(node: str = UrlPath(pattern=r"^[0-9]{1,10}$")) -> dict:
        return await change_links(links.disconnect(node))

    def gpio_status() -> dict:
        return {**gpio.status(), "fan": tx_fan.status()}

    @app.get("/api/gpio", response_model=GpioStatusResponse, dependencies=auth_dependencies)
    def get_gpio() -> dict:
        return gpio_status()

    @app.put("/api/gpio/{pin}", response_model=GpioStatusResponse, dependencies=auth_dependencies)
    async def put_gpio(pin: int, body: GpioOutputRequest, request: Request) -> dict:
        request.state.audit_detail = f"GPIO{pin} ({gpio.name(pin)}) {'on' if body.on else 'off'}"
        try:
            await settled(gpio.set_output(pin, body.on))
        except GpioError as error:
            raise HTTPException(status_code=409, detail=str(error))
        return gpio_status()

    @app.get("/api/monitor-receiver", response_model=MonitorReceiverStatus, dependencies=auth_dependencies)
    def get_monitor_receiver() -> MonitorReceiverStatus:
        return MonitorReceiverStatus(**monitor_receiver.status())

    @app.get("/api/link-radio", response_model=LinkRadioStatus, dependencies=auth_dependencies)
    def get_link_radio() -> LinkRadioStatus:
        return LinkRadioStatus(**link_radio.status(), **remote_base.status())

    @app.post("/api/link-radio/tune", response_model=LinkRadioStatus, dependencies=auth_dependencies)
    async def retune_remote_base() -> LinkRadioStatus:
        await settled(remote_base.retune())
        await asyncio.sleep(0)
        return LinkRadioStatus(**link_radio.status(), **remote_base.status())
