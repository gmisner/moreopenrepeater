"""Composition root: collaborator wiring and background loops.

`create_app` in `app.py` stays a thin FastAPI shell (middleware + route
registration). This module owns constructing the collaborators and the
lifespan that runs ticks, beacons, weather polls, and the other loops.
"""
from __future__ import annotations

import asyncio
import collections
import logging
import os
import time
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, NamedTuple, Optional

from fastapi import Depends, FastAPI, HTTPException, Request
from starlette.requests import HTTPConnection
from starlette.routing import Route

from audio_io.serial_lines import find_serial_ports
from controller import station_clock
from controller.events import SendLinkCommand
from controller.state_machine import RepeaterConfig
from link.aprs_client import APRSClient, format_frequency_comment, format_position_report, format_status_report
from link.asterisk_files import asterisk_files_from_env
from observability import log_event
from playout.renderer import TTS_PREFIX, ClipRenderer, UnknownClipError
from playout.tts import TTSError, detect_tts, piper_service_external
from wx.nws import fetch_active_alerts, fetch_zone_geometry, missing_zones

from .activity import FLUSH_SECONDS as ACTIVITY_FLUSH_SECONDS
from .activity import RETENTION_DAYS, ActivityRecorder, ActivityStore
from .agents import MCP_PATH, AgentAccess, AgentEndpoint, build_server
from .airport_weather import AirportWeather
from .allstar_audio import AllStarAudio, usrp_listen_from_env, usrp_settings_from_env
from .allstar_node import AllStarNode
from .arc_module import ArcModule
from .dmr import DmrBridge, dmr_dir_from_env
from .dmr_audio import DmrAudio, dmr_usrp_settings_from_env
from .remote_usrp import RemoteUsrpAudio
from .dmr_restart import DmrRestartControl, dmr_restart_settings_from_env
from .aprs_map import AprsReceiver, StationStore, spoken_summary
from .assets import AudioAssetStore
from .audit import RETENTION_DAYS as AUDIT_RETENTION_DAYS
from .audit import AuditLog
from .auth import (
    SESSION_COOKIE_NAME,
    AuthSettings,
    SessionStore,
    auth_settings_from_env,
    parse_basic_auth_header,
    verify_credentials,
)
from .auto_update import POLL_SECONDS as AUTO_UPDATE_POLL_SECONDS, AutoUpdater
from .autopatch import Autopatch, patch_settings_from_env
from .backup import BackupFolder, BackupSources
from .boards import run_amixer
from .control_codes import ControlCodes
from .gpio import GpioControl
from .health import CHECK_SECONDS as HEALTH_CHECK_SECONDS
from .health import HealthMonitor, RunMarker, SystemProbe, lockout_alert
from .time_sync import CHECK_SECONDS as TIME_CHECK_SECONDS
from .time_sync import FIRST_CHECK_SECONDS as TIME_FIRST_CHECK_SECONDS
from .time_sync import TimeSync
from .homeassistant import TOKEN_ENV as HOMEASSISTANT_TOKEN_ENV
from .homeassistant import HomeAssistant
from .hub import HubPoller, HubSiteStore
from .link_radio import LinkRadio
from .link_schedule import POLL_SECONDS as LINK_SCHEDULE_POLL_SECONDS, LinkScheduler
from .link_bridge import LinkBridge
from .links import LinkControl, LinkError
from .audio_devices import audio_devices_from_core, list_audio_devices, set_cache_path
from .host_hardware import serial_ports_from_core
from .audio_diagnostics_store import AudioDiagnosticsStore
from .live_audio import LiveAudio, primary_cm108_from_env, link_cm108_from_env
from .log_hub import LogHub, LogShipper
from .logging_config import configure_logging
from .mailbox import Mailbox, MailboxStore, is_mailbox_clip
from .monitor_receiver import MonitorReceiverService
from .net import POLL_SECONDS as NET_POLL_SECONDS
from .net import NetMode
from .node_directory import NodeDirectory
from .notify import Notifier
from .service.core_handle import CoreUnavailable
from .remote_mixer import RemoteMixer
from .split import CoreHardware, Unavailable
from .core_runtime import ANNOUNCEMENT_POLL_SECONDS, AnnouncementQueueFull, CoreRuntime, SplitCoreRuntime
from .persistence import StateStore
from .recordings import RecordingStore
from .remote_base import RemoteBase
from .service import RepeaterService
from .service.core_handle import CoreHandle
from .sip_trunk import SipTrunk
from .site_sensors import HISTORY_RETENTION_DAYS as SENSOR_HISTORY_DAYS
from .site_sensors import POLL_SECONDS_DEFAULT as SENSOR_POLL_SECONDS
from .site_sensors import SensorHistoryStore, SiteSensors
from .stream import Streamer
from .tokens import TokenStore
from .transcripts import API_KEY_ENV as TRANSCRIPTION_KEY_ENV
from .transcripts import VOSK_MODEL_ENV, Transcriber, VoskEngine
from .tx_fan import TxFan
from .tailscale import TailscaleControl, tailscale_settings_from_env
from .restart import RestartControl, restart_settings_from_env
from .updates import (
    ContainerInstall,
    UpdateChecker,
    Updater,
    channel_from_env,
    container_install_from_env,
    installed_version,
    repo_from_checkout,
    repo_from_env,
    updater_settings_from_env,
)
from .users import Role, UserStore
from .watchdog import Watchdog

REPO_DIR = Path(__file__).resolve().parent.parent.parent
WEB_DIR = REPO_DIR / "web"
_REPO_DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"
_tts_logger = logging.getLogger("moreopenrepeater.tts")


def _resolve_data_root(env: dict, repo_data_dir: Path) -> Path:
    """`MOREOPENREPEATER_DATA_DIR`, if set, overrides the default of a
    `data/` directory next to the repo (which only makes sense for an
    editable/source install, not a real packaged deployment)."""
    return Path(env.get("MOREOPENREPEATER_DATA_DIR") or str(repo_data_dir))


def _resolve_data_dir(env: dict, repo_data_dir: Path) -> Path:
    return _resolve_data_root(env, repo_data_dir) / "audio"


def _resolve_log_path(env: dict, repo_data_dir: Path) -> Path:
    return Path(env.get("MOREOPENREPEATER_LOG_PATH") or str(repo_data_dir / "moreopenrepeater.log"))


DEFAULT_DATA_DIR = _resolve_data_dir(os.environ, _REPO_DATA_DIR)
DEFAULT_STATE_PATH = _resolve_data_root(os.environ, _REPO_DATA_DIR) / "state.json"
DEFAULT_ACTIVITY_PATH = _resolve_data_root(os.environ, _REPO_DATA_DIR) / "activity.db"
DEFAULT_RECORDINGS_DIR = _resolve_data_root(os.environ, _REPO_DATA_DIR) / "recordings"
DEFAULT_MAILBOX_DIR = _resolve_data_root(os.environ, _REPO_DATA_DIR) / "mailbox"
DEFAULT_MONITOR_RECORDINGS_DIR = _resolve_data_root(os.environ, _REPO_DATA_DIR) / "monitor-recordings"
MAILBOX_TICK_SECONDS = 60.0
DEFAULT_VOSK_MODEL_DIR = _resolve_data_root(os.environ, _REPO_DATA_DIR) / "vosk-model"
TRANSCRIBE_POLL_SECONDS = 15.0
DEFAULT_USERS_PATH = _resolve_data_root(os.environ, _REPO_DATA_DIR) / "users.json"
DEFAULT_TOKENS_PATH = _resolve_data_root(os.environ, _REPO_DATA_DIR) / "tokens.json"
DEFAULT_AGENT_ACCESS_PATH = _resolve_data_root(os.environ, _REPO_DATA_DIR) / "agent-access.json"
DEFAULT_AUDIT_PATH = _resolve_data_root(os.environ, _REPO_DATA_DIR) / "audit.db"
DEFAULT_APRS_PATH = _resolve_data_root(os.environ, _REPO_DATA_DIR) / "aprs.db"
DEFAULT_NODE_LIST_PATH = _resolve_data_root(os.environ, _REPO_DATA_DIR) / "allstar-nodes.txt"
DEFAULT_ALERTS_PATH = _resolve_data_root(os.environ, _REPO_DATA_DIR) / "alerts.json"
DEFAULT_SENSORS_PATH = _resolve_data_root(os.environ, _REPO_DATA_DIR) / "sensors.db"
DEFAULT_LOG_SHIPPING_PATH = _resolve_data_root(os.environ, _REPO_DATA_DIR) / "log-shipping.json"
DEFAULT_RUN_MARKER_PATH = _resolve_data_root(os.environ, _REPO_DATA_DIR) / "run-state.json"
DEFAULT_AUDIO_DIAGNOSTICS_COUNTERS_PATH = (
    _resolve_data_root(os.environ, _REPO_DATA_DIR) / "audio-diagnostics-counters.json"
)
DEFAULT_NETS_PATH = _resolve_data_root(os.environ, _REPO_DATA_DIR) / "nets.json"
DEFAULT_AUTO_UPDATE_PATH = _resolve_data_root(os.environ, _REPO_DATA_DIR) / "auto-update.json"
DEFAULT_CONTROL_CODES_PATH = _resolve_data_root(os.environ, _REPO_DATA_DIR) / "control-codes.json"
DEFAULT_STREAM_PATH = _resolve_data_root(os.environ, _REPO_DATA_DIR) / "stream.json"
DEFAULT_HUB_SITES_PATH = _resolve_data_root(os.environ, _REPO_DATA_DIR) / "hub-sites.json"
DEFAULT_BACKUP_DIR = Path(
    os.environ.get("MOREOPENREPEATER_BACKUP_DIR") or _resolve_data_root(os.environ, _REPO_DATA_DIR) / "backups"
)
BACKUP_CHECK_SECONDS = 60.0
APRS_PRUNE_SECONDS = 300
ZONE_FETCHES_PER_POLL = 20
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")
# POSTs that don't change anything, left out of the audit log.
_UNAUDITED_PATHS = ("/api/audio/preview", "/api/modules/announce")
DEFAULT_LOG_PATH = _resolve_log_path(os.environ, _REPO_DATA_DIR)
APRS_DISABLED_POLL_SECONDS = 5.0
LINK_RECONNECT_DELAY_SECONDS = 5.0
LOGIN_FAILURE_DELAY_SECONDS = 1.0
WEATHER_DISABLED_POLL_SECONDS = 5.0

_aprs_logger = logging.getLogger("moreopenrepeater.aprs")
_announce_logger = logging.getLogger("moreopenrepeater.announcements")
_weather_logger = logging.getLogger("moreopenrepeater.weather")
_link_logger = logging.getLogger("moreopenrepeater.link")


def _loop_failed(area: str, what: str, **facts: str) -> None:
    """A background loop hit something it did not expect and carries on. For use inside an `except`: the traceback
    goes to the text log, and the event (`<area>.loop_failed`, code `<area>.unexpected`) has the exception's type."""
    log_event(
        logging.getLogger(f"moreopenrepeater.{area}"), logging.ERROR, f"{area}.loop_failed", f"unexpected error {what}",
        error_code=f"{area}.unexpected", exc_info=True, facts_in_text=False, **facts,
    )


class Identity(NamedTuple):
    username: Optional[str]  # None when auth is off
    role: Role
    token: Optional[str] = None  # the API token's name, when signed in with one

    @property
    def actor(self) -> Optional[str]:
        """Who the audit log says did it."""
        return f"{self.username} (token {self.token})" if self.token and self.username else self.username


_LOCAL = Identity(None, "admin")


class LinkSettings(NamedTuple):
    """AMI credentials for the local app_rpt node -- read from the
    environment rather than RepeaterConfig/the dashboard, since (unlike the
    rest of the config) this is a deployment credential, not something a
    browser client should be able to read back via GET /api/config."""

    host: str
    port: int
    username: str
    secret: str
    local_node_id: str


def link_settings_from_env() -> Optional[LinkSettings]:
    host = os.environ.get("MOREOPENREPEATER_AMI_HOST")
    if not host:
        return None
    return LinkSettings(
        host=host,
        port=int(os.environ.get("MOREOPENREPEATER_AMI_PORT", "5038")),
        username=os.environ.get("MOREOPENREPEATER_AMI_USER", "admin"),
        secret=os.environ.get("MOREOPENREPEATER_AMI_SECRET", ""),
        local_node_id=os.environ.get("MOREOPENREPEATER_AMI_NODE", ""),
    )


def aprs_beacon_packet(config: RepeaterConfig) -> str:
    """Info field for our beacon: a position report if located, else a status."""
    aprs = config.aprs
    comment = aprs.aprs_comment
    if aprs.aprs_frequency_mhz is not None:
        tone = aprs.aprs_tone_hz if aprs.aprs_tone_hz is not None else config.require_ctcss_hz
        frequency = format_frequency_comment(aprs.aprs_frequency_mhz, tone, aprs.aprs_offset_mhz)
        comment = f"{frequency} {comment}".rstrip()
    if aprs.aprs_lat is None or aprs.aprs_lon is None:
        return format_status_report(comment)
    table, code = aprs.aprs_symbol[0], aprs.aprs_symbol[1]
    return format_position_report(aprs.aprs_lat, aprs.aprs_lon, comment, table, code)




from dataclasses import dataclass, fields


@dataclass
class CoreBundle:
    """Service core, logging, weather fetch hooks, and hardware probes."""

    service: Optional[CoreHandle] = None
    start_background_tick: bool = True
    log_path: Optional[Path] = None
    state_store: Optional[StateStore] = None
    activity_store: Optional[ActivityStore] = None
    fetch_weather: Callable[..., dict] = fetch_active_alerts
    fetch_zone: Callable[..., Optional[dict]] = fetch_zone_geometry
    run_mixer: Callable[[list[str]], object] = run_amixer
    serial_ports: Callable[[], list[dict]] = find_serial_ports


@dataclass
class AuthBundle:
    """Sign-in, accounts, tokens, audit, and DTMF control codes."""

    auth_settings: Optional[AuthSettings] = None
    users: Optional[UserStore] = None
    tokens: Optional[TokenStore] = None
    agent_access: Optional[AgentAccess] = None
    audit: Optional[AuditLog] = None
    control_codes: Optional[ControlCodes] = None


@dataclass
class LinkingBundle:
    """AllStar/AMI links, autopatch, GPIO, fan, monitor, and link radio."""

    link_settings: Optional[LinkSettings] = None
    autopatch: Optional[Autopatch] = None
    sip_trunk: Optional[SipTrunk] = None
    allstar_node: Optional[AllStarNode] = None
    arc: Optional[ArcModule] = None
    gpio: Optional[GpioControl] = None
    tx_fan: Optional[TxFan] = None
    node_directory: Optional[NodeDirectory] = None
    links: Optional[LinkControl] = None
    link_radio: Optional[LinkRadio] = None
    remote_base: Optional[RemoteBase] = None
    monitor_receiver: Optional[MonitorReceiverService] = None
    monitor_recordings: Optional[RecordingStore] = None
    dmr: Optional[DmrBridge] = None
    dmr_audio: Optional[DmrAudio] = None


@dataclass
class MediaBundle:
    """Assets, live audio, recordings, stream, mailbox, and transcription."""

    assets_store: Optional[AudioAssetStore] = None
    live_audio: Optional[LiveAudio] = None
    audio_devices: Callable[[], list[dict]] = list_audio_devices
    recordings: Optional[RecordingStore] = None
    stream_store: Optional[StateStore] = None
    streamer: Optional[Streamer] = None
    mailbox_store: Optional[MailboxStore] = None
    transcriber: Optional[Transcriber] = None
    renderer: Optional[ClipRenderer] = None


@dataclass
class SiteOpsBundle:
    """APRS, Home Assistant, airport weather, sensors, hub, and nets."""

    aprs_stations: Optional[StationStore] = None
    homeassistant: Optional[HomeAssistant] = None
    airport_weather: Optional[AirportWeather] = None
    site_sensors: Optional[SiteSensors] = None
    sensor_history: Optional[SensorHistoryStore] = None
    hub_sites: Optional[HubSiteStore] = None
    hub_poller: Optional[HubPoller] = None
    net_store: Optional[StateStore] = None


@dataclass
class AdminOpsBundle:
    """Backups, updates, Tailscale, alerts, logs, health, and watchdog."""

    backups: Optional[BackupFolder] = None
    updater: Optional[Updater] = None
    update_checker: Optional[UpdateChecker] = None
    update_channel: Optional[str] = None
    container_install: Optional[ContainerInstall] = None
    auto_update_store: Optional[StateStore] = None
    tailscale: Optional[TailscaleControl] = None
    restarter: Optional[RestartControl] = None
    notifier: Optional[Notifier] = None
    log_hub: Optional[LogHub] = None
    log_shipper: Optional[LogShipper] = None
    run_marker: Optional[RunMarker] = None
    system_probe: Optional[SystemProbe] = None
    watchdog: Optional[Watchdog] = None
    time_sync: Optional[TimeSync] = None


_BAG_TYPES = (CoreBundle, AuthBundle, LinkingBundle, MediaBundle, SiteOpsBundle, AdminOpsBundle)
_FLAT_TO_BAG: dict[str, tuple[type, str]] = {}
for _bag_type in _BAG_TYPES:
    for _field in fields(_bag_type):
        _FLAT_TO_BAG[_field.name] = (_bag_type, _field.name)


@dataclass
class RuntimeBuilder:
    """Flat overrides for tests; packs into typed bags for AppRuntime."""

    service: Optional[CoreHandle] = None
    start_background_tick: bool = True
    assets_store: Optional[AudioAssetStore] = None
    log_path: Optional[Path] = None
    link_settings: Optional[LinkSettings] = None
    auth_settings: Optional[AuthSettings] = None
    state_store: Optional[StateStore] = None
    renderer: Optional[ClipRenderer] = None
    fetch_weather: Callable[..., dict] = fetch_active_alerts
    fetch_zone: Callable[..., Optional[dict]] = fetch_zone_geometry
    activity_store: Optional[ActivityStore] = None
    live_audio: Optional[LiveAudio] = None
    audio_devices: Callable[[], list[dict]] = list_audio_devices
    recordings: Optional[RecordingStore] = None
    users: Optional[UserStore] = None
    tokens: Optional[TokenStore] = None
    agent_access: Optional[AgentAccess] = None
    audit: Optional[AuditLog] = None
    aprs_stations: Optional[StationStore] = None
    autopatch: Optional[Autopatch] = None
    sip_trunk: Optional[SipTrunk] = None
    backups: Optional[BackupFolder] = None
    allstar_node: Optional[AllStarNode] = None
    arc: Optional[ArcModule] = None
    gpio: Optional[GpioControl] = None
    tx_fan: Optional[TxFan] = None
    node_directory: Optional[NodeDirectory] = None
    links: Optional[LinkControl] = None
    updater: Optional[Updater] = None
    update_checker: Optional[UpdateChecker] = None
    update_channel: Optional[str] = None
    container_install: Optional[ContainerInstall] = None
    tailscale: Optional[TailscaleControl] = None
    restarter: Optional[RestartControl] = None
    notifier: Optional[Notifier] = None
    log_hub: Optional[LogHub] = None
    log_shipper: Optional[LogShipper] = None
    run_marker: Optional[RunMarker] = None
    system_probe: Optional[SystemProbe] = None
    watchdog: Optional[Watchdog] = None
    time_sync: Optional[TimeSync] = None
    net_store: Optional[StateStore] = None
    auto_update_store: Optional[StateStore] = None
    control_codes: Optional[ControlCodes] = None
    homeassistant: Optional[HomeAssistant] = None
    airport_weather: Optional[AirportWeather] = None
    site_sensors: Optional[SiteSensors] = None
    sensor_history: Optional[SensorHistoryStore] = None
    stream_store: Optional[StateStore] = None
    streamer: Optional[Streamer] = None
    mailbox_store: Optional[MailboxStore] = None
    transcriber: Optional[Transcriber] = None
    monitor_recordings: Optional[RecordingStore] = None
    monitor_receiver: Optional[MonitorReceiverService] = None
    link_radio: Optional[LinkRadio] = None
    remote_base: Optional[RemoteBase] = None
    dmr: Optional[DmrBridge] = None
    dmr_audio: Optional[DmrAudio] = None
    hub_sites: Optional[HubSiteStore] = None
    hub_poller: Optional[HubPoller] = None
    run_mixer: Callable[[list[str]], object] = run_amixer
    serial_ports: Callable[[], list[dict]] = find_serial_ports

    def bundles(self) -> tuple[CoreBundle, AuthBundle, LinkingBundle, MediaBundle, SiteOpsBundle, AdminOpsBundle]:
        return (
            CoreBundle(
                service=self.service,
                start_background_tick=self.start_background_tick,
                log_path=self.log_path,
                state_store=self.state_store,
                activity_store=self.activity_store,
                fetch_weather=self.fetch_weather,
                fetch_zone=self.fetch_zone,
                run_mixer=self.run_mixer,
                serial_ports=self.serial_ports,
            ),
            AuthBundle(
                auth_settings=self.auth_settings,
                users=self.users,
                tokens=self.tokens,
                agent_access=self.agent_access,
                audit=self.audit,
                control_codes=self.control_codes,
            ),
            LinkingBundle(
                link_settings=self.link_settings,
                autopatch=self.autopatch,
                sip_trunk=self.sip_trunk,
                allstar_node=self.allstar_node,
                arc=self.arc,
                gpio=self.gpio,
                tx_fan=self.tx_fan,
                node_directory=self.node_directory,
                links=self.links,
                link_radio=self.link_radio,
                remote_base=self.remote_base,
                monitor_receiver=self.monitor_receiver,
                monitor_recordings=self.monitor_recordings,
                dmr=self.dmr,
                dmr_audio=self.dmr_audio,
            ),
            MediaBundle(
                assets_store=self.assets_store,
                live_audio=self.live_audio,
                audio_devices=self.audio_devices,
                recordings=self.recordings,
                stream_store=self.stream_store,
                streamer=self.streamer,
                mailbox_store=self.mailbox_store,
                transcriber=self.transcriber,
                renderer=self.renderer,
            ),
            SiteOpsBundle(
                aprs_stations=self.aprs_stations,
                homeassistant=self.homeassistant,
                airport_weather=self.airport_weather,
                site_sensors=self.site_sensors,
                sensor_history=self.sensor_history,
                hub_sites=self.hub_sites,
                hub_poller=self.hub_poller,
                net_store=self.net_store,
            ),
            AdminOpsBundle(
                backups=self.backups,
                updater=self.updater,
                update_checker=self.update_checker,
                update_channel=self.update_channel,
                container_install=self.container_install,
                auto_update_store=self.auto_update_store,
                tailscale=self.tailscale,
                restarter=self.restarter,
                notifier=self.notifier,
                log_hub=self.log_hub,
                log_shipper=self.log_shipper,
                run_marker=self.run_marker,
                system_probe=self.system_probe,
                watchdog=self.watchdog,
                time_sync=self.time_sync,
            ),
        )

    def build(self) -> "AppRuntime":
        core, auth, linking, media, site_ops, admin = self.bundles()
        return AppRuntime(core=core, auth=auth, linking=linking, media=media, site_ops=site_ops, admin=admin)


def bundles_from_overrides(**overrides: object) -> tuple[CoreBundle, AuthBundle, LinkingBundle, MediaBundle, SiteOpsBundle, AdminOpsBundle]:
    """Pack flat keyword overrides into typed bags (unknown keys raise TypeError)."""
    unknown = sorted(set(overrides) - set(_FLAT_TO_BAG))
    if unknown:
        raise TypeError("unexpected AppRuntime override(s): " + ", ".join(unknown))
    return RuntimeBuilder(**overrides).bundles()  # type: ignore[arg-type]


class AppRuntime:
    """Wired collaborators + lifespan loops for the FastAPI composition root."""

    def __init__(
        self,
        core: Optional[CoreBundle] = None,
        auth: Optional[AuthBundle] = None,
        linking: Optional[LinkingBundle] = None,
        media: Optional[MediaBundle] = None,
        site_ops: Optional[SiteOpsBundle] = None,
        admin: Optional[AdminOpsBundle] = None,
    ) -> None:
        """`state_store`, `activity_store` and `recordings` default to in-memory
        (or off) so tests never touch the real files under `data/`; the
        module-level `app` below opts in.
        `fetch_weather(lat, lon, contact)` and `fetch_zone(url, contact)` are swappable so tests stay offline."""
        core = core or CoreBundle()
        auth = auth or AuthBundle()
        linking = linking or LinkingBundle()
        media = media or MediaBundle()
        site_ops = site_ops or SiteOpsBundle()
        admin = admin or AdminOpsBundle()

        service = core.service
        start_background_tick = core.start_background_tick
        log_path = core.log_path
        state_store = core.state_store
        activity_store = core.activity_store
        fetch_weather = core.fetch_weather
        fetch_zone = core.fetch_zone
        run_mixer = core.run_mixer
        serial_ports = core.serial_ports

        auth_settings = auth.auth_settings
        users = auth.users
        tokens = auth.tokens
        agent_access = auth.agent_access
        audit = auth.audit
        control_codes = auth.control_codes

        link_settings = linking.link_settings
        autopatch = linking.autopatch
        sip_trunk = linking.sip_trunk
        allstar_node = linking.allstar_node
        arc = linking.arc
        gpio = linking.gpio
        tx_fan = linking.tx_fan
        node_directory = linking.node_directory
        links = linking.links
        link_radio = linking.link_radio
        remote_base = linking.remote_base
        monitor_receiver = linking.monitor_receiver
        monitor_recordings = linking.monitor_recordings
        dmr = linking.dmr
        dmr_audio = linking.dmr_audio

        assets_store = media.assets_store
        live_audio = media.live_audio
        audio_devices = media.audio_devices
        recordings = media.recordings
        stream_store = media.stream_store
        streamer = media.streamer
        mailbox_store = media.mailbox_store
        transcriber = media.transcriber
        renderer = media.renderer

        aprs_stations = site_ops.aprs_stations
        homeassistant = site_ops.homeassistant
        airport_weather = site_ops.airport_weather
        site_sensors = site_ops.site_sensors
        sensor_history = site_ops.sensor_history
        hub_sites = site_ops.hub_sites
        hub_poller = site_ops.hub_poller
        net_store = site_ops.net_store

        backups = admin.backups
        updater = admin.updater
        update_checker = admin.update_checker
        update_channel = admin.update_channel
        container_install = admin.container_install
        auto_update_store = admin.auto_update_store
        tailscale = admin.tailscale
        restarter = admin.restarter
        notifier = admin.notifier
        log_hub = admin.log_hub
        log_shipper = admin.log_shipper
        run_marker = admin.run_marker
        system_probe = admin.system_probe
        watchdog = admin.watchdog
        time_sync = admin.time_sync or TimeSync.offline()  # the real one (the NTP server, the network) is the module-level app's

        log_path = log_path or DEFAULT_LOG_PATH
        log_hub = log_hub or LogHub()
        configure_logging(log_path, hub=log_hub)
        agent_box: list = [None]  # filled by attach_agent before lifespan runs
        assets_store = assets_store or AudioAssetStore(DEFAULT_DATA_DIR)
        recordings = recordings or RecordingStore(None)
        mailbox_store = mailbox_store or MailboxStore(None, None)
        monitor_recordings = monitor_recordings or RecordingStore(None)

        def clip_recording_path(clip_id: str) -> Path:
            return mailbox_store.path_for(clip_id) if is_mailbox_clip(clip_id) else recordings.path_for(clip_id)

        # Apart from the core, this process still previews clips and says which voices there are (the Identification
        # page, "play" on an announcement), so it needs the voice. In a container install that is the Piper service, the
        # same one the core speaks with; the API has no speech program of its own, so without Piper there is no engine to
        # find or warn about here.
        renderer = renderer or ClipRenderer(
            assets_store.path_for,
            tts=detect_tts() if not getattr(service, "is_remote", False) or piper_service_external() else None,
            recording_path=clip_recording_path,
        )
        service = service or RepeaterService(state_store=state_store)
        if service.renderer is None:
            service.renderer = renderer
        # The station's time zone, for what this process says or shows as a time of day (the core does the same for
        # its own). Registered before the other config listeners so they already see the new zone. Apart from the
        # core, nothing is known until the core has been read: the container's own zone holds until then.
        try:
            saved_now = service.saved_config
        except CoreUnavailable:
            saved_now = None
        station_clock.follow(service.add_config_listener, saved_now)
        remote_activity = service.remote_activity_store()
        if remote_activity is not None:
            # The core records the activity (it sees every transmission) and keeps the history;
            # this process reads it from the core.
            activity_store = remote_activity
        else:
            if service.activity is None:
                service.activity = ActivityRecorder(activity_store or ActivityStore())
            activity_store = service.activity.store
        if getattr(service, "is_remote", False):
            service.attach_log_hub(log_hub)  # the Logs page shows the core's log lines too
            # The core owns these and runs in its own process; this process holds no device.
            # Their status is the core's, read over the socket (split.CoreHardware); acting on them is not yet.
            if audio_devices is list_audio_devices:  # not set by the caller: this process has no audio libraries, the core does
                audio_devices = audio_devices_from_core(service)
            if serial_ports is find_serial_ports:  # likewise: only the core knows which ports it was given
                serial_ports = serial_ports_from_core(service)
            if run_mixer is run_amixer:  # likewise: the core has the sound card and amixer, this process has neither
                run_mixer = RemoteMixer(service)
            live_audio = live_audio or CoreHardware("live_audio", service, monitor=service.remote_audio_monitor("live"))
            monitor_receiver = monitor_receiver or CoreHardware(
                "monitor_receiver", service, monitor=service.remote_audio_monitor("monitor")
            )
            link_radio = link_radio or CoreHardware("link_radio", service)
            remote_base = remote_base or CoreHardware("remote_base", service)
            gpio = gpio or CoreHardware("gpio", service)
            tx_fan = tx_fan or CoreHardware("tx_fan", service)
            autopatch = autopatch or CoreHardware("autopatch", service)
            # The SIP trunk is set up over AMI, a network call with no device and no host file, so the
            # API owns it. It reads the same MOREOPENREPEATER_AMI_* settings the core does.
            sip_trunk = sip_trunk or SipTrunk(patch_settings_from_env(os.environ))
            # The node and the bridge are in their own containers. Their files are volumes this process is given, and it
            # edits them for the setup pages; the audio is the core's, which it is told where the node and bridge are.
            # With no volume given they are only what the core reports.
            node_files = (
                asterisk_files_from_env(
                    os.environ, backup_dir=DEFAULT_DATA_DIR / "asterisk-backups", node_in_container=True
                )
                if os.environ.get("MOREOPENREPEATER_ASTERISK_CONFIG_DIR") else None
            )
            if allstar_node is None and node_files is not None:
                allstar_node = AllStarNode(
                    node_files,
                    patch_settings_from_env(os.environ),
                    RemoteUsrpAudio(service, "allstar", "allstar_node"),
                    listen=usrp_listen_from_env(os.environ),
                    address=os.environ.get("MOREOPENREPEATER_USRP_ADDRESS"),
                )
            allstar_node = allstar_node or CoreHardware("allstar_node", service, asynchronous=True)
            dmr_folder = dmr_dir_from_env(os.environ)
            if dmr is None and dmr_folder is not None:
                dmr_audio = dmr_audio or RemoteUsrpAudio(service, "dmr", "dmr")
                dmr = DmrBridge(
                    dmr_folder,
                    dmr_audio,
                    DmrRestartControl(dmr_restart_settings_from_env(os.environ)),
                    usrp=dmr_usrp_settings_from_env(os.environ),
                    bridge_seeds_config=True,
                )
            dmr_audio = dmr_audio or Unavailable("dmr_audio")
            dmr = dmr or CoreHardware("dmr", service, asynchronous=True)
        diagnostics_store = AudioDiagnosticsStore(StateStore(DEFAULT_AUDIO_DIAGNOSTICS_COUNTERS_PATH))
        if live_audio is None:
            cm108, rx_cm108 = primary_cm108_from_env(os.environ)
            live_audio = LiveAudio(
                service,
                renderer,
                cm108=cm108,
                rx_cm108=rx_cm108,
                recordings=recordings,
                run_mixer=run_mixer,
                diagnostics_store=diagnostics_store,
            )
        elif live_audio._diagnostics_store is not None:
            diagnostics_store = live_audio._diagnostics_store
        monitor_receiver = monitor_receiver or MonitorReceiverService(service, renderer.sample_rate, monitor_recordings)
        cm108 = live_audio.cm108
        link_radio = link_radio or LinkRadio(
            service,
            renderer,
            sending=lambda: live_audio.repeating_voice,
            attach_port=live_audio.set_port,
            find_cm108=lambda: link_cm108_from_env(os.environ, cm108),
            run_mixer=run_mixer,
            diagnostics_store=diagnostics_store,
        )
        service.link_radio_play = link_radio.play_clip
        remote_base = remote_base or RemoteBase(service)
        gpio = gpio or GpioControl(service, cm108)
        service.programming.gpio_command = gpio.run_command
        autopatch = autopatch or Autopatch(service, patch_settings_from_env(os.environ))
        sip_trunk = sip_trunk or SipTrunk(autopatch.settings)
        allstar_node = allstar_node or AllStarNode(
            asterisk_files_from_env(os.environ, backup_dir=DEFAULT_DATA_DIR / "asterisk-backups"),
            autopatch.settings,
            AllStarAudio(service, None),
            listen=usrp_listen_from_env(os.environ),
            address=os.environ.get("MOREOPENREPEATER_USRP_ADDRESS"),
            manual=usrp_settings_from_env(os.environ),
        )
        dmr_audio = dmr_audio or DmrAudio(service, dmr_usrp_settings_from_env(os.environ))
        dmr = dmr or DmrBridge(
            dmr_dir_from_env(os.environ),
            dmr_audio,
            DmrRestartControl(dmr_restart_settings_from_env(os.environ)),
            usrp=dmr_usrp_settings_from_env(os.environ),
        )
        # Arc scaffold: present always, inactive unless arc_enabled (ADR 0011).
        def _arc_config():
            try:
                return service.config
            except CoreUnavailable:
                return {
                    "arc_enabled": False,
                    "arc_site_id": 0,
                    "arc_spike_loopback": False,
                    "gmrs_mode": False,
                }

        arc = arc or ArcModule(_arc_config, service=service)
        if getattr(arc, "_service", None) is None:
            arc.attach_service(service)
        arc.start()
        link_settings = link_settings if link_settings is not None else link_settings_from_env()
        node_directory = node_directory if node_directory is not None else NodeDirectory(None)
        links = links or LinkControl(
            service, node_directory, lambda: (link_settings.local_node_id if link_settings else "") or allstar_node.node or ""
        )
        link_scheduler = LinkScheduler(links, lambda: service.config.link_schedules)
        nets = NetMode(service, links, net_store)
        try:
            gmrs_mode = [service.saved_config.gmrs_mode]
        except CoreUnavailable:  # the core has not been reached yet; the first read is not a change
            gmrs_mode = [None]

        async def drop_links(node: Optional[str] = None) -> None:
            try:
                await (links.disconnect(node) if node else links.disconnect_all())
            except LinkError as error:
                log_event(
                    _link_logger, logging.WARNING, "link.drop_failed", f"couldn't drop links for GMRS mode: {error}",
                    error_code="link.drop", exception=type(error).__name__, facts_in_text=False,
                )

        def gmrs_changed(_config: RepeaterConfig) -> None:
            on = service.saved_config.gmrs_mode
            if on and gmrs_mode[0] is False and links.client is not None:
                asyncio.get_running_loop().create_task(drop_links())
            gmrs_mode[0] = on

        service.add_config_listener(gmrs_changed)
        auth_settings = auth_settings if auth_settings is not None else auth_settings_from_env(os.environ)
        sessions = SessionStore()
        users = users if users is not None else UserStore()
        users.reserved_username = auth_settings.username if auth_settings else None
        tokens = tokens if tokens is not None else TokenStore()
        agent_access = agent_access if agent_access is not None else AgentAccess()
        audit = audit or AuditLog()
        audit_hook = lambda actor, action, detail: audit.record(time.time(), actor, action, detail)
        service.register_macro_handler("audit", audit_hook)
        nets.audit_hook = audit_hook
        control_codes = control_codes or ControlCodes(None)
        service.programming.code_checker = control_codes.check
        service.programming.codes_locked = control_codes.locked
        hub_sites = hub_sites if hub_sites is not None else HubSiteStore()
        hub_poller = hub_poller if hub_poller is not None else HubPoller()
        homeassistant = homeassistant or HomeAssistant(service, os.environ.get(HOMEASSISTANT_TOKEN_ENV))
        airport_weather = airport_weather or AirportWeather(service)
        service.weather.metar_text = lambda: airport_weather.text("")
        site_sensors = site_sensors or SiteSensors(
            service, history=sensor_history or SensorHistoryStore()
        )
        streamer = streamer or Streamer(live_audio.monitor, stream_store, lambda: renderer.sample_rate)
        mailbox = Mailbox(service, mailbox_store, renderer, net_active=lambda: nets.current is not None)
        mailbox.audit_hook = audit_hook
        transcriber = transcriber or Transcriber(
            service, [recordings, mailbox_store, monitor_recordings],
            VoskEngine(Path(os.environ.get(VOSK_MODEL_ENV) or DEFAULT_VOSK_MODEL_DIR)),
            os.environ.get(TRANSCRIPTION_KEY_ENV),
        )
        public_listeners: collections.Counter[str] = collections.Counter()
        aprs_stations = aprs_stations or StationStore()
        aprs_receiver = AprsReceiver(aprs_stations, lambda: service.config)
        service.add_config_listener(lambda _config: aprs_receiver.settings_changed())

        def aprs_window_start() -> float:
            return time.time() - service.config.aprs.aprs_map_hours * 3600

        # The NWS alerts are the API's (it does the polling), so it words the weather and the core says it.
        service.register_macro_handler("weather", service.weather.summary_text)
        service.register_macro_handler(
            "aprs", lambda: spoken_summary(aprs_stations.stations(aprs_window_start()), service.config, time.time())
        )
        backups = backups or BackupFolder(None)
        updater = updater or Updater(updater_settings_from_env(os.environ))
        container_install = container_install or container_install_from_env(os.environ)
        update_checker = update_checker or UpdateChecker(repo_from_checkout(REPO_DIR) or repo_from_env(os.environ))
        update_channel = update_channel or channel_from_env(os.environ)
        tailscale = tailscale or TailscaleControl(tailscale_settings_from_env(os.environ))
        restarter = restarter or RestartControl(restart_settings_from_env(os.environ))

        def installed_sha() -> str:
            version = installed_version(REPO_DIR)
            return version["sha"] if version else ""

        auto_updater = AutoUpdater(
            auto_update_store, updater, update_checker, lambda: update_channel, installed_sha, service.idle_seconds
        )
        auto_updater.audit_hook = audit_hook
        notifier = notifier or Notifier()
        notifier.station = lambda: service.config.callsign
        notifier.audit_hook = lambda at, action, detail: audit.record(at, "alerts", action, detail)
        service.lockout_hook = lambda locked_out: notifier.post(lockout_alert(locked_out))
        log_shipper = log_shipper or LogShipper(log_hub)
        try:
            log_shipper.set_callsign(service.config.callsign)
        except CoreUnavailable:  # the core has not been reached yet
            service.add_config_listener(lambda config: log_shipper.set_callsign(config.callsign))
        if log_shipper.active:
            log_shipper.start()
        data_root = _resolve_data_root(os.environ, _REPO_DATA_DIR)
        set_cache_path(data_root / "audio-device-ids.json")

        def _cm108_path(interface) -> Optional[str]:
            return None if interface is None else getattr(interface, "path", None) or getattr(
                getattr(interface, "device", None), "path", None
            )

        def _cm108_ensure(interface) -> None:
            if interface is not None:
                interface.ensure_open()

        health = HealthMonitor(
            notifier,
            system_probe or SystemProbe(data_root),
            run_marker or RunMarker(None),
            # The core watches its own audio and devices; this process has none to check.
            **(
                {}
                if getattr(service, "is_remote", False)
                else dict(
                    audio_status=lambda: live_audio.status(),
                    cm108_path=lambda: _cm108_path(cm108),
                    cm108_ensure=lambda: _cm108_ensure(cm108),
                    rx_cm108_path=lambda: _cm108_path(getattr(live_audio, "rx_cm108", None)),
                    rx_cm108_ensure=lambda: _cm108_ensure(getattr(live_audio, "rx_cm108", None)),
                    link_audio_status=lambda: link_radio.status(),
                    link_cm108_path=lambda: _cm108_path(link_radio.cm108),
                    link_cm108_ensure=lambda: _cm108_ensure(link_radio.cm108),
                )
            ),
            update_status=updater.status,
        )
        tx_fan = tx_fan or TxFan(service, cm108, temperature=health.probe.temperature_c)
        backup_sources = BackupSources(
            service, users, assets_store, recordings, activity_store, audit, hub_sites=hub_sites
        )
        watchdog = watchdog or Watchdog()
        if getattr(service, "is_remote", False):
            # The core runs in its own process: nothing here starts a device (core_runtime.SplitCoreRuntime).
            core_runtime = SplitCoreRuntime(service)
        else:
            core_runtime = CoreRuntime(
                service=service,
                renderer=renderer,
                live_audio=live_audio,
                monitor_receiver=monitor_receiver,
                link_radio=link_radio,
                remote_base=remote_base,
                gpio=gpio,
                tx_fan=tx_fan,
                autopatch=autopatch,
                allstar_node=allstar_node,
                dmr=dmr,
                dmr_audio=dmr_audio,
                watchdog=watchdog,
                remember_stall=lambda stalled: health.marker.remember(watchdog=stalled),
            )

        def auth_enabled() -> bool:
            """On once there's an env admin or any stored user -- so adding the
            first user from an open dashboard turns sign-in on."""
            return auth_settings is not None or bool(users)

        def check_login(username: str, password: str) -> Optional[Identity]:
            if auth_settings is not None and verify_credentials(username, password, auth_settings):
                return Identity(username, "admin")
            user = users.authenticate(username, password)
            return Identity(user.username, user.role) if user else None

        def role_of(username: str) -> Optional[Role]:
            if auth_settings is not None and username == auth_settings.username:
                return "admin"
            user = users.get(username)
            return user.role if user else None

        def identify(conn: HTTPConnection) -> Optional[Identity]:
            """Accepts the dashboard's session cookie, an API token
            (`Authorization: Bearer ...`), or HTTP Basic (for curl/scripts).
            Roles are looked up on every request, so a role change or deletion
            applies immediately."""
            if not auth_enabled():
                return _LOCAL
            header = conn.headers.get("Authorization") or ""
            scheme, _, value = header.partition(" ")
            if scheme.lower() == "bearer":
                record = tokens.verify(value.strip())
                role = role_of(record.username) if record else None
                return Identity(record.username, role, record.name) if record and role else None
            credentials = parse_basic_auth_header(header or None)
            if credentials:
                return check_login(*credentials)
            username = sessions.username_for(conn.cookies.get(SESSION_COOKIE_NAME))
            if username is None:
                return None
            if auth_settings is not None and username == auth_settings.username:
                return Identity(username, "admin")
            user = users.get(username)
            return Identity(username, user.role) if user else None

        async def bind_stream_identity(conn: HTTPConnection) -> Callable[[], Optional[Identity]]:
            """Look up live session/role state without hashing a Basic password per frame."""
            credentials = parse_basic_auth_header(conn.headers.get("Authorization"))
            if not auth_enabled() or credentials is None:
                return lambda: identify(conn)

            username, password = credentials
            if auth_settings is not None and verify_credentials(username, password, auth_settings):
                return lambda: Identity(username, "admin")

            account = users.get(username)
            authenticated = await asyncio.to_thread(users.authenticate, username, password)
            if authenticated is None or authenticated != account:
                return lambda: None
            return lambda: Identity(username, account.role) if users.get(username) == account else None

        def require_auth(request: Request) -> None:
            # No WWW-Authenticate header: it would make browsers pop their
            # native Basic Auth dialog over the dashboard's own login page
            # whenever a fetch() hits an expired session.
            identity = identify(request)
            if identity is None:
                raise HTTPException(status_code=401, detail="Not authenticated")
            request.state.identity = identity
            if identity.role == "listener":
                raise HTTPException(status_code=403, detail="Listener accounts can only use the listening page")
            if identity.role == "viewer" and request.method not in SAFE_METHODS:
                raise HTTPException(status_code=403, detail="Your account is read-only")

        def require_admin(request: Request) -> None:
            if request.state.identity.role != "admin":
                raise HTTPException(status_code=403, detail="Only admins can do that")

        def require_person(request: Request) -> None:
            # A leaked token shouldn't be able to make itself more tokens or accounts.
            if request.state.identity.token:
                raise HTTPException(status_code=403, detail="API tokens can't manage users or tokens")

        def require_transmit_allowed(request: Request) -> None:
            if request.state.identity.token and not agent_access.transmit:
                raise HTTPException(
                    status_code=403,
                    detail="API tokens can't make the repeater transmit until an admin allows it (Users → Agent access)",
                )

        auth_dependencies = [Depends(require_auth)]
        admin_dependencies = [Depends(require_auth), Depends(require_admin)]
        account_dependencies = [*admin_dependencies, Depends(require_person)]
        transmit_dependencies = [Depends(require_auth), Depends(require_transmit_allowed)]

        link_bridge: Optional[LinkBridge] = None
        if link_settings is not None:
            link_bridge = LinkBridge(
                service,
                link_settings,
                node=lambda: allstar_node.node or "",
                on_client=lambda client: setattr(links, "client", client),
                on_linked=drop_links,
            )
            if getattr(service, "is_remote", False):
                # The core is in its own process: it sends a macro's link command here, and only if we say we handle it.
                service.register_macro_handler("link", link_bridge.command)
            else:
                def link_sink(command: SendLinkCommand) -> None:
                    pending = link_bridge.command(command.node_id, command.command)
                    if pending is not None:
                        asyncio.create_task(pending)

                service.set_link_command_sink(link_sink)

        async def link_schedule_loop() -> None:
            while True:
                await asyncio.sleep(LINK_SCHEDULE_POLL_SECONDS)
                try:
                    await link_scheduler.tick(service.wall_now())
                except Exception:
                    _loop_failed("link", "in the link schedule", loop="schedule")

        async def send_aprs_beacon() -> None:
            config = service.config
            aprs = config.aprs
            client = APRSClient(aprs.aprs_server, aprs.aprs_port, aprs.aprs_callsign)
            await client.connect()
            try:
                await client.send_packet(aprs_beacon_packet(config))
            finally:
                await client.close()

        async def aprs_beacon_loop() -> None:
            while True:
                aprs = service.config.aprs
                if not (aprs.aprs_enabled and aprs.aprs_callsign):
                    await asyncio.sleep(APRS_DISABLED_POLL_SECONDS)
                    continue
                try:
                    await send_aprs_beacon()
                    log_event(
                        _aprs_logger, logging.INFO, "aprs.beacon_sent", f"APRS beacon sent to {aprs.aprs_server}:{aprs.aprs_port}",
                        server=aprs.aprs_server, port=aprs.aprs_port, facts_in_text=False,
                    )
                except OSError:
                    log_event(
                        _aprs_logger, logging.ERROR, "aprs.beacon_failed", "APRS beacon failed",
                        error_code="aprs.beacon", server=aprs.aprs_server, port=aprs.aprs_port, exc_info=True, facts_in_text=False,
                    )
                await asyncio.sleep(aprs.aprs_beacon_interval)

        async def render_and_queue(clip: str, *, on_linked_radio: bool = False) -> None:
            try:
                await core_runtime.render_and_queue(clip, on_linked_radio=on_linked_radio)
            except AnnouncementQueueFull:
                raise HTTPException(status_code=429, detail="Too many announcements are already waiting to play")

        async def aprs_prune_loop() -> None:
            while True:
                await asyncio.sleep(APRS_PRUNE_SECONDS)
                await asyncio.get_running_loop().run_in_executor(None, aprs_stations.prune, aprs_window_start())

        async def weather_schedule_loop() -> None:
            """Routine METAR / alert-summary announcements on wx_schedule_minutes."""
            while True:
                await asyncio.sleep(ANNOUNCEMENT_POLL_SECONDS)
                try:
                    if not service.weather_schedule_due():
                        continue
                    on_linked_radio = service.config.weather.wx_schedule_on_linked_radio
                    text = await asyncio.get_running_loop().run_in_executor(
                        None, service.scheduled_weather_text
                    )
                    if not text:
                        continue
                    clip = TTS_PREFIX + text
                    log_event(_weather_logger, logging.INFO, "weather.scheduled_due", "scheduled weather announcement due")
                    if service.net_active and service.saved_config.net_hold_announcements:
                        service.defer_announcement(clip, on_linked_radio=on_linked_radio)
                        continue
                    await render_and_queue(clip, on_linked_radio=on_linked_radio)
                except (UnknownClipError, TTSError, HTTPException):
                    log_event(
                        _weather_logger, logging.ERROR, "weather.announce_failed", "couldn't play scheduled weather announcement",
                        error_code="weather.announce", kind="scheduled", exc_info=True, facts_in_text=False,
                    )
                except CoreUnavailable:
                    raise  # the core is not reached yet: the supervisor starts this loop again
                except Exception:
                    _loop_failed("weather", "in scheduled weather", loop="schedule")

        async def check_weather(announce: bool) -> None:
            config = service.config
            wx, aprs = config.weather, config.aprs
            if wx.wx_lat is None or wx.wx_lon is None:
                raise HTTPException(status_code=400, detail="Set the station location for weather alerts first")
            try:
                data = await asyncio.get_running_loop().run_in_executor(
                    None, fetch_weather, wx.wx_lat, wx.wx_lon, config.callsign
                )
            except (OSError, ValueError) as error:  # URLError/timeouts are OSErrors; bad JSON is a ValueError
                log_event(
                    _weather_logger, logging.WARNING, "weather.check_failed", f"NWS alert check failed: {error}",
                    error_code="weather.fetch", exception=type(error).__name__, facts_in_text=False,
                )
                service.weather_poll_failed(str(error))
                return
            for clip in service.weather_polled(data, announce=announce):
                try:
                    await render_and_queue(clip)
                except (UnknownClipError, TTSError, HTTPException):
                    # Not the clip: it is the text of the alert. Which alert is in weather.alert_announced.
                    log_event(
                        _weather_logger, logging.ERROR, "weather.announce_failed", "couldn't announce a weather alert",
                        error_code="weather.announce", kind="alert", exc_info=True, facts_in_text=False,
                    )
            if aprs.aprs_map_enabled:
                await fetch_zone_shapes(config.callsign)

        zone_shapes: dict[str, dict] = {}

        async def fetch_zone_shapes(contact: str) -> None:
            alerts = service.weather_alerts
            wanted = {z for a in alerts for z in a.zones}
            for zone in [z for z in zone_shapes if z not in wanted]:
                del zone_shapes[zone]
            for zone in missing_zones(alerts, zone_shapes)[:ZONE_FETCHES_PER_POLL]:
                try:
                    shape = await asyncio.get_running_loop().run_in_executor(None, fetch_zone, zone, contact)
                except Exception as error:  # noqa: BLE001 -- the map just goes without that outline
                    log_event(
                        _weather_logger, logging.WARNING, "weather.zone_failed", f"couldn't fetch NWS zone {zone}: {error}",
                        error_code="weather.fetch", zone=zone, exception=type(error).__name__, facts_in_text=False,
                    )
                    continue
                if shape:
                    zone_shapes[zone] = shape

        async def weather_loop() -> None:
            while True:
                wx = service.config.weather
                if not (wx.wx_alerts_enabled and wx.wx_lat is not None and wx.wx_lon is not None):
                    await asyncio.sleep(WEATHER_DISABLED_POLL_SECONDS)
                    continue
                try:
                    await check_weather(announce=True)
                except CoreUnavailable:
                    raise  # the core is not reached yet: the supervisor starts this loop again
                except Exception:
                    # Keep polling: a missed severe-weather alert is worse than a noisy log.
                    _loop_failed("weather", "checking NWS alerts", loop="alerts")
                await asyncio.sleep(wx.wx_poll_interval)

        async def mailbox_loop() -> None:
            loop = asyncio.get_running_loop()
            while True:
                await asyncio.sleep(MAILBOX_TICK_SECONDS)
                try:
                    await loop.run_in_executor(None, mailbox.prune)
                    mailbox.remind()
                except CoreUnavailable:
                    raise  # the core is not reached yet: the supervisor starts this loop again
                except Exception:
                    _loop_failed("mailbox", "in the mailbox")

        async def transcribe_loop() -> None:
            loop = asyncio.get_running_loop()
            while True:
                await asyncio.sleep(TRANSCRIBE_POLL_SECONDS)
                if service.config.transcription_engine == "off":
                    continue
                try:
                    await loop.run_in_executor(None, transcriber.run_pending)
                except CoreUnavailable:
                    raise  # the core is not reached yet: the supervisor starts this loop again
                except Exception:
                    _loop_failed("transcripts", "transcribing")

        async def net_loop() -> None:
            while True:
                await asyncio.sleep(NET_POLL_SECONDS)
                try:
                    await nets.tick()
                except CoreUnavailable:
                    raise  # the core is not reached yet: the supervisor starts this loop again
                except Exception:
                    _loop_failed("net", "in net mode")

        async def auto_update_loop() -> None:
            loop = asyncio.get_running_loop()
            while True:
                await asyncio.sleep(AUTO_UPDATE_POLL_SECONDS)
                try:
                    await loop.run_in_executor(None, auto_updater.tick)  # runs git and calls GitHub
                except CoreUnavailable:
                    raise  # the core is not reached yet: the supervisor starts this loop again
                except Exception:
                    _loop_failed("updates", "in automatic updates")

        async def backup_loop() -> None:
            loop = asyncio.get_running_loop()
            while True:
                await asyncio.sleep(BACKUP_CHECK_SECONDS)
                await loop.run_in_executor(None, backups.run_schedule, backup_sources, service.config, time.time())

        async def activity_flush_loop() -> None:
            while True:
                await asyncio.sleep(ACTIVITY_FLUSH_SECONDS)
                await asyncio.get_running_loop().run_in_executor(None, activity_store.flush)

        async def health_loop() -> None:
            loop = asyncio.get_running_loop()
            for alert in await loop.run_in_executor(None, health.started):
                notifier.post(alert)
            while True:
                await asyncio.sleep(HEALTH_CHECK_SECONDS)
                try:
                    for alert in await loop.run_in_executor(None, health.check):
                        notifier.post(alert)
                except CoreUnavailable:
                    raise  # the core is not reached yet: the supervisor starts this loop again
                except Exception:
                    _loop_failed("alerts", "checking the system's health")

        async def time_loop() -> None:
            # Gentle: one UDP packet every ten minutes. Not on the health loop's 30 seconds, and never waited for by anything.
            await asyncio.sleep(TIME_FIRST_CHECK_SECONDS)
            while True:
                try:
                    for alert in await time_sync.poll():
                        notifier.post(alert)
                except CoreUnavailable:
                    raise  # the core is not reached yet: the supervisor starts this loop again
                except Exception:
                    _loop_failed("time", "checking the clock")
                await asyncio.sleep(TIME_CHECK_SECONDS)

        async def sensor_loop() -> None:
            loop = asyncio.get_running_loop()
            while True:
                config = service.config
                if not config.sensors_enabled or not config.site_sensors:
                    await asyncio.sleep(SENSOR_POLL_SECONDS)
                    continue
                try:
                    for alert in await loop.run_in_executor(None, site_sensors.poll):
                        notifier.post(alert)
                    await loop.run_in_executor(
                        None,
                        site_sensors.history.prune,
                        time.time() - SENSOR_HISTORY_DAYS * 86400,
                    )
                except CoreUnavailable:
                    raise  # the core is not reached yet: the supervisor starts this loop again
                except Exception:
                    _loop_failed("sensors", "polling site sensors")
                await asyncio.sleep(float(config.sensors_poll_interval or SENSOR_POLL_SECONDS))

        async def supervised(make) -> None:
            """Run a background loop, and start it again if it cannot proceed because the core has not
            been reached yet (a loop that reads the settings would otherwise end for good at start-up,
            when the API comes up before the core). Anything else is the loop's own to handle."""
            while True:
                try:
                    await make()
                    return
                except CoreUnavailable:
                    await asyncio.sleep(2.0)

        @asynccontextmanager
        async def lifespan(_app: FastAPI):
            # One process still runs the core and the API together. The core's
            # steps are in `CoreRuntime` and the rest are here, interleaved in the
            # order this lifespan has always used. (Stage 3 slice 5, #229.)
            tasks: list[asyncio.Task] = []
            core_runtime.start_fan()
            if start_background_tick:
                core_runtime.start_tick(tasks)
                tasks.append(asyncio.create_task(supervised(lambda: aprs_beacon_loop())))
                core_runtime.start_announcements(tasks)
                tasks.append(asyncio.create_task(supervised(lambda: weather_schedule_loop())))
                tasks.append(asyncio.create_task(supervised(lambda: weather_loop())))
                tasks.append(asyncio.create_task(supervised(lambda: aprs_receiver.run())))
                tasks.append(asyncio.create_task(supervised(lambda: aprs_prune_loop())))
                activity_store.prune((datetime.now() - timedelta(days=RETENTION_DAYS)).timestamp())
                audit.prune((datetime.now() - timedelta(days=AUDIT_RETENTION_DAYS)).timestamp())
                loop = asyncio.get_running_loop()
                await core_runtime.start_tts()
                core_runtime.warm_renderer(loop)
                tasks.append(asyncio.create_task(supervised(lambda: backup_loop())))
                tasks.append(asyncio.create_task(supervised(lambda: net_loop())))
                tasks.append(asyncio.create_task(supervised(lambda: auto_update_loop())))
                tasks.append(asyncio.create_task(supervised(lambda: streamer.run())))
                tasks.append(asyncio.create_task(supervised(lambda: mailbox_loop())))
                tasks.append(asyncio.create_task(supervised(lambda: transcribe_loop())))
                tasks.append(asyncio.create_task(supervised(lambda: health_loop())))
                tasks.append(asyncio.create_task(supervised(lambda: time_loop())))
                tasks.append(asyncio.create_task(supervised(lambda: sensor_loop())))
                tasks.append(asyncio.create_task(supervised(lambda: activity_flush_loop())))
                core_runtime.start_long_id(tasks)
                if link_settings is not None:
                    assert link_bridge is not None
                    tasks.append(asyncio.create_task(supervised(lambda: link_bridge.run())))
                    tasks.append(asyncio.create_task(supervised(lambda: node_directory.run())))
                    tasks.append(asyncio.create_task(supervised(lambda: link_schedule_loop())))
                await core_runtime.start_audio_and_links(loop, tasks)

                arc_lifecycle_lock = asyncio.Lock()
                arc_mesh_started = False

                async def _reconcile_arc_lifecycle() -> None:
                    """Start/stop Arc transport without racing a parallel refresh.

                    Config listeners used to always ``start_transport()``, which
                    rebuilt peer sessions while the 2s loop (or another refresh)
                    still held the previous hub — handshake stayed up on the old
                    objects, module ``ready_peers`` read the new empty ones (#393).
                    """
                    nonlocal arc_mesh_started
                    arc.start()
                    wanted = arc._wanted_session_keys()
                    transport = getattr(arc, "_transport", None)
                    if arc.transport_wanted():
                        same_peers = (
                            transport is not None
                            and list(getattr(arc, "_session_keys", [])) == wanted
                        )
                        if not same_peers:
                            await arc.start_transport()
                    elif transport is not None:
                        await arc.stop_transport()
                    if arc.relay_wanted():
                        if getattr(arc, "_relay", None) is None:
                            await arc.start_relay()
                    elif getattr(arc, "_relay", None) is not None:
                        await arc.stop_relay()
                    if arc.meshtastic_wanted():
                        if not arc_mesh_started:
                            await arc.start_meshtastic()
                            arc_mesh_started = True
                    elif arc_mesh_started:
                        await arc.stop_meshtastic()
                        arc_mesh_started = False
                    # Dedicated LinkAudio slots + optional USRP lab bind (never set_arc).
                    await arc.reconcile_gateway_labs()
                    arc.reconcile_gateway_link_audio()

                async def arc_reconcile_loop() -> None:
                    """Start/stop Arc after the core is up and when config changes.

                    Lifespan often runs before `core connected`, so a one-shot
                    start would see CoreUnavailable and leave transport null.
                    """
                    while True:
                        _ = service.config  # raises CoreUnavailable → supervised retry
                        try:
                            async with arc_lifecycle_lock:
                                await _reconcile_arc_lifecycle()
                        except Exception as error:
                            _link_logger.warning("arc reconcile failed: %s", error)
                        await asyncio.sleep(2.0)

                def _schedule_arc_refresh(_config: object = None) -> None:
                    try:
                        asyncio.get_running_loop().create_task(
                            arc_reconcile_once(),
                            name="arc-refresh",
                        )
                    except RuntimeError:
                        return

                async def arc_reconcile_once() -> None:
                    try:
                        _ = service.config
                        async with arc_lifecycle_lock:
                            await _reconcile_arc_lifecycle()
                    except CoreUnavailable:
                        return
                    except Exception as error:
                        _link_logger.warning("arc refresh failed: %s", error)

                service.add_config_listener(_schedule_arc_refresh)
                on_connect = getattr(service, "on_connect", None)
                if callable(on_connect):
                    on_connect(_schedule_arc_refresh)
                tasks.append(asyncio.create_task(supervised(lambda: arc_reconcile_loop())))
                core_runtime.notify_ready()
            core_runtime.start_io()
            async with agent_box[0].running():
                yield
            if start_background_tick:
                core_runtime.announce_stopping()
            await arc.stop_meshtastic()
            await arc.stop_relay()
            await arc.stop_transport()
            for task in tasks:
                task.cancel()
            await core_runtime.stop_devices()
            activity_store.flush()
            site_sensors.history.flush()
            await core_runtime.stop_tts()
            if start_background_tick:
                health.stopping()

        self.start_background_tick = start_background_tick
        self.service = service
        self.log_path = log_path
        self.log_hub = log_hub
        self.assets_store = assets_store
        self.activity_store = activity_store
        self.recordings = recordings
        self.mailbox_store = mailbox_store
        self.monitor_recordings = monitor_recordings
        self.renderer = renderer
        self.core_runtime = core_runtime
        self.live_audio = live_audio
        self.monitor_receiver = monitor_receiver
        self.link_radio = link_radio
        self.remote_base = remote_base
        self.gpio = gpio
        self.autopatch = autopatch
        self.sip_trunk = sip_trunk
        self.allstar_node = allstar_node
        self.arc = arc
        self.dmr = dmr
        self.dmr_audio = dmr_audio
        self.link_settings = link_settings
        self.node_directory = node_directory
        self.links = links
        self.link_scheduler = link_scheduler
        self.nets = nets
        self.auth_settings = auth_settings
        self.sessions = sessions
        self.users = users
        self.tokens = tokens
        self.agent_access = agent_access
        self.audit = audit
        self.control_codes = control_codes
        self.hub_sites = hub_sites
        self.hub_poller = hub_poller
        self.homeassistant = homeassistant
        self.airport_weather = airport_weather
        self.site_sensors = site_sensors
        self.streamer = streamer
        self.transcriber = transcriber
        self.public_listeners = public_listeners
        self.aprs_stations = aprs_stations
        self.aprs_receiver = aprs_receiver
        self.backups = backups
        self.updater = updater
        self.update_checker = update_checker
        self.update_channel = update_channel
        self.container_install = container_install
        self.tailscale = tailscale
        self.restarter = restarter
        self.auto_updater = auto_updater
        self.notifier = notifier
        self.log_shipper = log_shipper
        self.health = health
        self.time_sync = time_sync
        self.tx_fan = tx_fan
        self.backup_sources = backup_sources
        self.watchdog = watchdog
        self.zone_shapes = zone_shapes
        self.audio_devices = audio_devices
        self.serial_ports = serial_ports
        self.run_mixer = run_mixer
        self.auth_enabled = auth_enabled
        self.check_login = check_login
        self.role_of = role_of
        self.identify = identify
        self.bind_stream_identity = bind_stream_identity
        self.auth_dependencies = auth_dependencies
        self.admin_dependencies = admin_dependencies
        self.account_dependencies = account_dependencies
        self.transmit_dependencies = transmit_dependencies
        self.aprs_window_start = aprs_window_start
        self.render_and_queue = render_and_queue
        self.check_weather = check_weather
        self.lifespan = lifespan
        self._agent_box = agent_box
        self.agent_endpoint = None

    def attach_agent(self, app: FastAPI) -> AgentEndpoint:
        """MCP endpoint needs the FastAPI app; call once after `FastAPI(...)`."""
        endpoint = AgentEndpoint(build_server(lambda: app), self.identify)
        self._agent_box[0] = endpoint
        self.agent_endpoint = endpoint
        app.router.routes.append(Route(MCP_PATH, endpoint))
        return endpoint
