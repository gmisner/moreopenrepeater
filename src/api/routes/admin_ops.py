"""Backups, software updates, and outbound alert settings."""
from __future__ import annotations

import asyncio
import os
import shutil
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional, Sequence

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from audio_io.cm108 import find_interfaces
from audio_io.serial_lines import find_serial_ports

from ..split import safe_status
from ..audio_diagnostics import collect_audio_diagnostics
from ..audit import AuditLog
from ..backup import BackupFolder, BackupSources, backup_name, write_backup
from ..health import HealthMonitor
from ..audio_devices import list_audio_devices
from ..live_audio import LiveAudio
from ..log_hub import SECRET_FIELDS as LOG_SHIPPING_SECRET_FIELDS
from ..log_hub import LogHub, LogShipper
from ..allstar_node import AllStarNode
from ..models import (
    AlertSettingsRequest,
    AlertSettingsResponse,
    AlertTestResponse,
    AlertsResponse,
    AutoUpdateSettings,
    BackupFolderResponse,
    BackupRestoreResponse,
    LogShippingResponse,
    LogShippingSettingsRequest,
    LogShippingSettingsResponse,
    LogShippingTestResponse,
    RestartResponse,
    SavedBackupResponse,
    ServicesResponse,
    TailscaleResponse,
    TailscaleServeRequest,
    TailscaleUpRequest,
    UpdateChannel,
    UpdateCheckResponse,
    UpdateRequest,
    UpdatesResponse,
)
from ..notify import SECRET_FIELDS, Notifier
from ..restart import RestartControl
from ..service.core_handle import ApiCoreHandle
from ..auto_update import AutoUpdater
from ..log_history import LogHistory
from ..remote_host_facts import RemoteHostFacts
from ..service_health import MODULE_HEALTH_ENV, collect_services, parse_module_health_env, services_attention
from ..support_bundle import bundle_callsign, runner_with_mixer, support_bundle_name, write_support_bundle
from ..tailscale import TailscaleControl, read_log as read_tailscale_log
from ..time_sync import TimeSync, read_container_status
from ..updates import ContainerInstall, UpdateChecker, Updater, check_container, installed_version, read_log
from ..winlink import WinlinkStatus


def _audio_devices_for_bundle(list_devices: Callable[[], list]) -> list:
    """The sound cards for the bundle: what the dashboard shows (the core's, in the container install). Why not, when it can't."""
    try:
        return list(list_devices())
    except Exception as error:  # noqa: BLE001 - the bundle is for when things are broken
        return [{"error": f"couldn't list audio devices: {error}"}]


def _core_log_lines(service: ApiCoreHandle, log_hub: Optional[LogHub]) -> Optional[list[str]]:
    """The core's log, when it is another process: the log hub holds its lines with this process's. None otherwise (the
    log file already has everything)."""
    if log_hub is None or not getattr(service, "is_remote", False):
        return None
    entries, _ = log_hub.since(0, 5000)
    return [entry.line for entry in entries]


def _core_host_facts(service: ApiCoreHandle) -> Optional[RemoteHostFacts]:
    """Asks the core for what it sees of the host (its kernel log), when the core is another process. None otherwise: this
    process reads the host's own log."""
    return RemoteHostFacts(service) if getattr(service, "is_remote", False) else None


def _winlink_present(winlink: Optional[WinlinkStatus]) -> bool:
    """True when the gateway has left activity files (the compose profile has run)."""
    if winlink is None or not winlink.settings.gateway_host:
        return False
    directory = winlink.settings.status_dir
    if not directory:
        return False
    path = Path(directory)
    try:
        return path.is_dir() and any(path.iterdir())
    except OSError:
        return False


def _allstar_snapshot(node: object) -> Optional[dict]:
    if not isinstance(node, AllStarNode):
        return None
    available = node._files is not None and node._manual is None
    if not available:
        return None
    return {
        "available": True,
        "error": node._check_writable(),
        "audio": node.audio.status(),
    }


def register(
    app: FastAPI,
    *,
    service: ApiCoreHandle,
    log_history: Optional[LogHistory] = None,
    backups: BackupFolder,
    backup_sources: BackupSources,
    audit: AuditLog,
    updater: Updater,
    update_checker: UpdateChecker,
    update_channel: str,
    auto_updater: AutoUpdater,
    notifier: Notifier,
    health: HealthMonitor,
    live_audio: LiveAudio,
    log_path: Path,
    log_shipper: LogShipper,
    restore_backup_file: Callable,
    repo_dir: Path,
    admin_dependencies: Sequence,
    auth_dependencies: Sequence,
    tailscale: TailscaleControl,
    restarter: RestartControl,
    audio_devices: Optional[Callable[[], list]] = None,
    run_mixer: Optional[Callable] = None,
    log_hub: Optional[LogHub] = None,
    container_install: Optional[ContainerInstall] = None,
    time_sync: Optional[TimeSync] = None,
    winlink: Optional[WinlinkStatus] = None,
    allstar_node: Optional[object] = None,
    link_radio: Optional[object] = None,
    mapped_devices: Optional[object] = None,
) -> None:
    @app.get("/api/backup", dependencies=admin_dependencies)
    def download_backup(request: Request, recordings: bool = False) -> FileResponse:
        now = time.time()
        fd, name = tempfile.mkstemp(suffix=".zip")
        os.close(fd)
        path = Path(name)
        try:
            write_backup(path, backup_sources, recordings, now)
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        # A GET, so the middleware skips it -- but it hands out password hashes.
        audit.record(now, request.state.identity.actor or "local", "download backup", "with recordings" if recordings else "")
        return FileResponse(
            path,
            media_type="application/zip",
            filename=backup_name(service.config.callsign, now),
            background=BackgroundTask(path.unlink, missing_ok=True),
        )

    @app.get("/api/support-bundle", dependencies=admin_dependencies)
    def download_support_bundle(request: Request) -> FileResponse:
        now = time.time()
        fd, name = tempfile.mkstemp(suffix=".zip")
        os.close(fd)
        path = Path(name)
        try:
            write_support_bundle(
                path,
                service=service,
                log_path=log_path,
                repo_dir=repo_dir,
                update_channel=update_channel,
                live_audio_status=safe_status(live_audio),
                system_readings=health.probe.readings(),
                updater=updater,
                now=now,
                receiver_openings=list(reversed(live_audio.openings)),
                audio_glitches=list(reversed(live_audio.glitches)),
                audio_diagnostics=collect_audio_diagnostics(
                    service, live_audio, link_radio, mapped_devices=mapped_devices, now=now,
                ),
                last_unexpected_stop=health.last_unexpected_stop,
                audio_devices=_audio_devices_for_bundle(audio_devices or list_audio_devices),
                serial_ports=find_serial_ports(),
                cm108_interfaces=find_interfaces(),
                cm108_path=getattr(getattr(live_audio.cm108, "device", None), "path", None),
                log_history=log_history,
                core_log_lines=_core_log_lines(service, log_hub),
                core_host_facts=_core_host_facts(service),
                **({"run": runner_with_mixer(run_mixer)} if run_mixer is not None else {}),
            )
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        audit.record(now, request.state.identity.actor or "local", "download support bundle", "")
        return FileResponse(
            path,
            media_type="application/zip",
            filename=support_bundle_name(bundle_callsign(service), now),
            background=BackgroundTask(path.unlink, missing_ok=True),
        )

    @app.post("/api/backup/restore", response_model=BackupRestoreResponse, dependencies=admin_dependencies)
    async def restore_uploaded_backup(request: Request, file: UploadFile = File(...)) -> dict:
        request.state.audit_detail = file.filename or ""
        loop = asyncio.get_running_loop()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "backup.zip"
            with path.open("wb") as out:
                await loop.run_in_executor(None, shutil.copyfileobj, file.file, out)
            return await loop.run_in_executor(None, restore_backup_file, path, loop)

    def backup_folder_response() -> BackupFolderResponse:
        return BackupFolderResponse(
            enabled=backups.enabled,
            directory=str(backups.directory) if backups.directory else None,
            last_error=backups.last_error,
            backups=[
                SavedBackupResponse(
                    name=b.name, created_at=datetime.fromtimestamp(b.created_at), size=b.size, contents=b.contents
                )
                for b in backups.list()
            ],
        )

    def saved_backup_path(name: str) -> Path:
        try:
            return backups.path_for(name)
        except KeyError:
            raise HTTPException(status_code=404, detail=f"No backup named {name!r}") from None

    @app.get("/api/backups", response_model=BackupFolderResponse, dependencies=admin_dependencies)
    def list_backups() -> BackupFolderResponse:
        return backup_folder_response()

    @app.post("/api/backups", response_model=BackupFolderResponse, dependencies=admin_dependencies)
    async def create_saved_backup() -> BackupFolderResponse:
        if not backups.enabled:
            raise HTTPException(status_code=409, detail="No backup folder is set up")
        config = service.config
        try:
            await asyncio.get_running_loop().run_in_executor(
                None, backups.create, backup_sources, config.backup_include_recordings, time.time()
            )
        except OSError as error:
            raise HTTPException(status_code=507, detail=f"Couldn't save the backup: {error}") from None
        return backup_folder_response()

    @app.get("/api/backups/{name}", dependencies=admin_dependencies)
    def download_saved_backup(name: str, request: Request) -> FileResponse:
        path = saved_backup_path(name)
        audit.record(time.time(), request.state.identity.actor or "local", "download backup", name)
        return FileResponse(path, media_type="application/zip", filename=name)

    @app.delete("/api/backups/{name}", response_model=BackupFolderResponse, dependencies=admin_dependencies)
    def delete_saved_backup(name: str) -> BackupFolderResponse:
        saved_backup_path(name).unlink(missing_ok=True)
        return backup_folder_response()

    @app.post("/api/backups/{name}/restore", response_model=BackupRestoreResponse, dependencies=admin_dependencies)
    async def restore_saved_backup(name: str, request: Request) -> dict:
        request.state.audit_detail = name
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, restore_backup_file, saved_backup_path(name), loop)

    @app.get("/api/updates", response_model=UpdatesResponse, dependencies=admin_dependencies)
    def get_updates() -> dict:
        if container_install is not None:
            return {
                "available": False,  # nothing in the API can rebuild or restart a container
                "channel": container_install.channel,
                "version": container_install.version,
                "status": None,
                "auto": auto_updater.status(),
                "install": "container",
                "container": {"branch": container_install.branch, "channel": container_install.channel, "repo": container_install.repo},
            }
        return {
            "available": updater.available,
            "channel": update_channel,
            "version": installed_version(repo_dir),
            "status": updater.status(),
            "auto": auto_updater.status(),
        }

    @app.put("/api/updates/auto", response_model=UpdatesResponse, dependencies=admin_dependencies)
    def set_auto_update(body: AutoUpdateSettings, request: Request) -> dict:
        if container_install is not None:
            raise HTTPException(status_code=409, detail="Automatic updates aren't available in the container install. Run ./update.sh on the host.")
        request.state.audit_detail = f"{body.start}-{body.end}" if body.enabled else "off"
        auto_updater.update_settings(**body.model_dump())
        return get_updates()

    @app.get("/api/updates/check", response_model=UpdateCheckResponse, dependencies=admin_dependencies)
    def check_for_update(channel: Optional[UpdateChannel] = None, refresh: bool = False) -> dict:
        if container_install is not None:  # it follows its checkout's branch, whatever channel was asked for
            return check_container(update_checker, container_install, refresh=refresh)
        if channel is None:
            raise HTTPException(status_code=422, detail="channel is required")
        version = installed_version(repo_dir)
        return update_checker.check(channel, version["sha"] if version else "", refresh=refresh)

    @app.get("/api/updates/log", response_model=list[str], dependencies=admin_dependencies)
    def get_update_log() -> list[str]:
        return read_log(updater.settings) if updater.settings else []

    @app.post("/api/updates", response_model=UpdatesResponse, dependencies=admin_dependencies)
    def start_update(body: UpdateRequest, request: Request) -> dict:
        request.state.audit_detail = body.channel
        if container_install is not None:
            raise HTTPException(status_code=409, detail="This install can't update itself. On the host, run ./update.sh in the docker folder.")
        if not updater.available:
            raise HTTPException(status_code=409, detail="Updates are only available on installs made with install-pi.sh")
        if updater.busy():
            raise HTTPException(status_code=409, detail="An update is already in progress")
        try:
            updater.request(body.channel)
        except OSError as error:
            raise HTTPException(status_code=500, detail=f"Couldn't ask the updater: {error.strerror or error}") from None
        return get_updates()

    @app.get("/api/restart", response_model=RestartResponse, dependencies=admin_dependencies)
    def get_restart() -> dict:
        return restarter.status()

    @app.post("/api/restart", response_model=RestartResponse, dependencies=admin_dependencies)
    def request_restart(request: Request) -> dict:
        request.state.audit_detail = "service"
        if not restarter.available:
            raise HTTPException(status_code=409, detail="Restart is only available on installs made with install-pi.sh")
        if restarter.status()["requested"]:
            raise HTTPException(status_code=409, detail="A restart is already in progress")
        try:
            restarter.request()
        except OSError as error:
            raise HTTPException(status_code=500, detail=f"Couldn't ask for a restart: {error.strerror or error}") from None
        return restarter.status()

    async def services_list() -> list[dict]:
        logd = log_history
        now = time.time()
        time_container = None
        time_status_file_exists = False
        if time_sync is not None and time_sync._status_dir is not None:
            status_path = Path(time_sync._status_dir) / "status.json"
            time_status_file_exists = status_path.is_file()
            time_container = read_container_status(time_sync._status_dir, now)
        winlink_status = None
        if winlink is not None and winlink.settings.gateway_host:
            try:
                winlink_status = await winlink.status()
            except Exception:  # noqa: BLE001 - services must never fail the alerts page
                winlink_status = {"enabled": False, "checks": [], "problems": []}
        return collect_services(
            core_remote=bool(getattr(service, "is_remote", False)),
            core_socket=getattr(service, "socket_path", None),
            logd_configured=bool(logd and logd.configured),
            logd_socket=getattr(logd, "socket_path", None) if logd else None,
            time_container=time_container,
            time_status_file_exists=time_status_file_exists,
            time_now=now,
            winlink_status=winlink_status,
            winlink_present=_winlink_present(winlink),
            allstar_status=_allstar_snapshot(allstar_node),
            # Optional Stage 4 modules (TCP /health). Omitted when unset; unreachable → failed row.
            module_endpoints=parse_module_health_env(os.environ.get(MODULE_HEALTH_ENV) or ""),
        )

    async def alerts_response() -> dict:
        settings = notifier.settings
        services = await services_list()
        return {
            "settings": AlertSettingsResponse(**{k: getattr(settings, k) for k in AlertSettingsResponse.model_fields}),
            "secrets_set": {name: bool(getattr(settings, name)) for name in SECRET_FIELDS},
            "channels": notifier.channels,
            "recent": [{**entry, "at": datetime.fromtimestamp(entry["at"])} for entry in notifier.recent],
            "system": health.probe.readings(),
            "last_unexpected_stop": health.last_unexpected_stop,
            "services": services,
        }

    # System readings may run vcgencmd; winlink probes are async and cached.
    @app.get("/api/alerts", response_model=AlertsResponse, dependencies=admin_dependencies)
    async def get_alerts() -> dict:
        return await alerts_response()

    @app.get("/api/services", response_model=ServicesResponse, dependencies=auth_dependencies)
    async def get_services() -> dict:
        services = await services_list()
        return {"services": services, "attention": services_attention(services)}

    @app.put("/api/alerts", response_model=AlertsResponse, dependencies=admin_dependencies)
    async def put_alerts(body: AlertSettingsRequest, request: Request) -> dict:
        changes = body.model_dump(exclude_none=True)
        request.state.audit_detail = ", ".join(
            name for name, value in changes.items() if value != getattr(notifier.settings, name)
        )
        notifier.update(**changes)
        return await alerts_response()

    @app.post("/api/alerts/test", response_model=AlertTestResponse, dependencies=admin_dependencies)
    async def test_alerts() -> dict:
        if not notifier.channels:
            raise HTTPException(status_code=409, detail="Set up at least one way to send alerts first")
        return {"results": await notifier.send_test()}

    def log_shipping_response() -> dict:
        settings = log_shipper.settings
        return {
            "settings": LogShippingSettingsResponse(
                enabled=settings.enabled,
                min_level=settings.min_level,
                batch_seconds=settings.batch_seconds,
                batch_lines=settings.batch_lines,
            ),
            "secrets_set": {name: bool(getattr(settings, name)) for name in LOG_SHIPPING_SECRET_FIELDS},
            "active": log_shipper.active,
            "last_error": log_shipper.last_error,
            "last_sent_at": datetime.fromtimestamp(log_shipper.last_sent_at) if log_shipper.last_sent_at else None,
            "lines_sent": log_shipper.lines_sent,
        }

    @app.get("/api/log-shipping", response_model=LogShippingResponse, dependencies=admin_dependencies)
    def get_log_shipping() -> dict:
        return log_shipping_response()

    @app.put("/api/log-shipping", response_model=LogShippingResponse, dependencies=admin_dependencies)
    def put_log_shipping(body: LogShippingSettingsRequest, request: Request) -> dict:
        changes = body.model_dump(exclude_none=True)
        request.state.audit_detail = ", ".join(
            name for name, value in changes.items() if value != getattr(log_shipper.settings, name, None)
        )
        try:
            log_shipper.update(**changes)
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from None
        log_shipper.set_callsign(service.config.callsign)
        return log_shipping_response()

    @app.post("/api/log-shipping/test", response_model=LogShippingTestResponse, dependencies=admin_dependencies)
    def test_log_shipping() -> dict:
        if not log_shipper.settings.url:
            raise HTTPException(status_code=409, detail="Set an ingest URL first")
        log_shipper.set_callsign(service.config.callsign)
        return {"error": log_shipper.send_test()}

    def tailscale_response() -> dict:
        return tailscale.snapshot()

    def ask_tailscale(action: str, auth_key: str | None = None) -> dict:
        if not tailscale.available:
            raise HTTPException(
                status_code=409,
                detail="Remote access is only available on installs made with install-pi.sh",
            )
        if tailscale.busy():
            raise HTTPException(status_code=409, detail="A Tailscale change is already in progress")
        try:
            tailscale.request(action, auth_key)
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from None
        except OSError as error:
            raise HTTPException(status_code=500, detail=f"Couldn't ask Tailscale: {error.strerror or error}") from None
        return tailscale_response()

    @app.get("/api/tailscale", response_model=TailscaleResponse, dependencies=admin_dependencies)
    def get_tailscale() -> dict:
        return tailscale_response()

    @app.get("/api/tailscale/log", response_model=list[str], dependencies=admin_dependencies)
    def get_tailscale_log() -> list[str]:
        return read_tailscale_log(tailscale.settings) if tailscale.settings else []

    @app.post("/api/tailscale/install", response_model=TailscaleResponse, dependencies=admin_dependencies)
    def install_tailscale(request: Request) -> dict:
        request.state.audit_detail = "install"
        return ask_tailscale("install")

    @app.post("/api/tailscale/up", response_model=TailscaleResponse, dependencies=admin_dependencies)
    def join_tailscale(body: TailscaleUpRequest, request: Request) -> dict:
        request.state.audit_detail = "auth key" if (body.auth_key or "").strip() else "login link"
        return ask_tailscale("up", body.auth_key)

    @app.post("/api/tailscale/serve", response_model=TailscaleResponse, dependencies=admin_dependencies)
    def set_tailscale_serve(body: TailscaleServeRequest, request: Request) -> dict:
        action = "serve-on" if body.enabled else "serve-off"
        request.state.audit_detail = "on" if body.enabled else "off"
        return ask_tailscale(action)

    @app.post("/api/tailscale/down", response_model=TailscaleResponse, dependencies=admin_dependencies)
    def leave_tailscale(request: Request) -> dict:
        request.state.audit_detail = "leave"
        return ask_tailscale("down")
