"""Thin orchestration facade over repeater feature collaborators.

Owns the controller tick loop, status snapshot/pubsub, and wiring. Feature
clusters (programming, weather, patch, config, links) live in sibling modules.

Prefer collaborators for feature work: ``programming`` holds macro/DTMF hooks,
``patch.calls`` is the live autopatch, and config/weather/links own their state.
This class stays the public surface for tick, snapshot, simulate, and config.
"""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime
from typing import Callable, Optional, Union

from controller.announcements import Announcement, AnnouncementScheduler
from audio_io.openings import ctcss_strength_log_fields
from controller.events import (
    AssertPTT,
    CodedCommand,
    COSChanged,
    CTCSSChanged,
    ControllerCommand,
    ControllerEvent,
    CtcssStrengthSnapshot,
    DialPatch,
    DTMFDigit,
    HangupPatch,
    MailboxCommand,
    PlayAudio,
    RunAction,
    SendLinkCommand,
)
from controller.macros import Macro
from controller.modes import effective_config, held_reason
from controller.config import RepeaterConfig
from observability import log_event
from controller.state_machine import IDLE, PATCH, PRIORITY_NORMAL, RECEIVING, RepeaterController
from playout.renderer import ClipRenderer
from wx.nws import WeatherAlert

from ..activity import ActivityRecorder
from ..persistence import StateStore
from .config_persist import ConfigPersistence
from .core_handle import CommandRefused
from .links import LinkSupport
from .patch import PatchSupport
from .programming import Programming
from .protocols import AudioOutput
from .snapshot import (
    StatusSnapshot,
    announcements_from_snapshot,
    config_from_snapshot,
    macros_from_snapshot,
)
from .weather import WeatherSupport

_logger = logging.getLogger("moreopenrepeater.service")


class RepeaterService:
    def __init__(
        self,
        config: Optional[RepeaterConfig] = None,
        macros: Optional[list[Macro]] = None,
        clock: Callable[[], float] = time.monotonic,
        link_command_sink: Callable[[SendLinkCommand], None] = lambda command: None,
        state_store: Optional[StateStore] = None,
        renderer: Optional[ClipRenderer] = None,
        announcements: Optional[list[Announcement]] = None,
        wall_clock: Callable[[], datetime] = datetime.now,
        activity: Optional[ActivityRecorder] = None,
    ) -> None:
        """`clock` is monotonic and drives the controller's timers;
        `wall_clock` is naive local time and drives scheduled announcements."""
        self._clock = clock
        self._wall_clock = wall_clock
        self._link_command_sink = link_command_sink
        self._state_store = state_store
        self.renderer = renderer
        self.activity = activity
        self.audio_output: Optional[AudioOutput] = None
        # Plays a clip on the Linked Radio TX (announcements with on_linked_radio).
        self.link_radio_play: Optional[Callable[[str], None]] = None
        self.lockout_hook: Optional[Callable[[bool], None]] = None  # stuck-carrier lockout engaged/cleared
        self.net_active = False
        saved = state_store.load() if state_store is not None else None
        if saved is not None:
            config = config_from_snapshot(saved)
            macros = macros_from_snapshot(saved)
            announcements = announcements_from_snapshot(saved)
            _logger.info("loaded saved state from %s", state_store.path)
        saved_config = config or RepeaterConfig()
        self.controller = RepeaterController(
            effective_config(saved_config),
            macros=macros or [],
            now=clock(),
            clip_duration=self._clip_duration,
        )
        self._config = ConfigPersistence(self, saved_config)
        self._weather = WeatherSupport(self)
        self._links = LinkSupport(self)
        self._patch = PatchSupport(self)
        self._programming = Programming(self, AnnouncementScheduler(announcements or [], wall_clock()))
        self.ptt_active = False
        self.cos_active = False
        self.ctcss_hz: Optional[float] = None
        self.last_clip: Optional[str] = None
        self._last_state = self.controller.state
        self._repeating = False
        self._kerchunks_filtered = 0
        self._locked_out = False
        self._subscribers: set["asyncio.Queue[StatusSnapshot]"] = set()
        self._last_status_fp: object | None = None

    # --- collaborators (public so hooks can move onto them over time) ---

    @property
    def programming(self) -> Programming:
        return self._programming

    @property
    def weather(self) -> WeatherSupport:
        return self._weather

    @property
    def patch(self) -> PatchSupport:
        return self._patch

    @property
    def config_persist(self) -> ConfigPersistence:
        return self._config

    @property
    def links(self) -> LinkSupport:
        return self._links

    # --- state mirrors kept flat for existing call sites ---

    @property
    def scheduler(self) -> AnnouncementScheduler:
        return self._programming.scheduler

    @property
    def weather_tracker(self):
        return self._weather.tracker

    @property
    def weather_alerts(self) -> list[WeatherAlert]:
        return self._weather.alerts

    @weather_alerts.setter
    def weather_alerts(self, value: list[WeatherAlert]) -> None:
        self._weather.alerts = value

    @property
    def weather_last_checked(self) -> Optional[datetime]:
        return self._weather.last_checked

    @weather_last_checked.setter
    def weather_last_checked(self, value: Optional[datetime]) -> None:
        self._weather.last_checked = value

    @property
    def weather_last_error(self) -> Optional[str]:
        return self._weather.last_error

    @weather_last_error.setter
    def weather_last_error(self, value: Optional[str]) -> None:
        self._weather.last_error = value

    @property
    def linked_nodes(self) -> set[str]:
        return self._links.nodes

    @linked_nodes.setter
    def linked_nodes(self, value: set[str]) -> None:
        self._links.nodes = value

    @property
    def link_audio(self) -> bool:
        return self._links.audio

    @link_audio.setter
    def link_audio(self, value: bool) -> None:
        self._links.audio = value

    # --- config / mode ---

    @property
    def config(self) -> RepeaterConfig:
        """The settings in force: the saved ones with net mode and GMRS mode applied."""
        return self.controller.config

    @property
    def saved_config(self) -> RepeaterConfig:
        """The settings as the user saved them, without any mode's changes."""
        return self._config.saved

    def held_reason(self, feature: str) -> str:
        """Why `feature` ("autopatch", "links", "aprs") is off right now although it's switched on, else ""."""
        return held_reason(self._config.saved, self.net_active, feature)

    def set_net_active(self, active: bool) -> None:
        if active == self.net_active:
            return
        _logger.info("net mode %s", "on" if active else "off")
        self.net_active = active
        self._config.apply(self._config.saved)

    def idle_seconds(self) -> float:
        """How long nobody, local or linked, has used the repeater; 0 while
        it's transmitting, on a call, or running a net."""
        if self.net_active or self.controller.state != IDLE:
            return 0.0
        return self.controller.quiet_for(self._clock())

    def wall_now(self) -> datetime:
        return self._wall_clock()

    @property
    def repeating(self) -> bool:
        """Whether received audio should go out the transmitter: normally
        while RECEIVING, and during an autopatch call whenever a user talks."""
        state = self.controller.state
        return state == RECEIVING or (state == PATCH and self.controller.carrier_present)

    def set_link_command_sink(self, sink: Callable[[SendLinkCommand], None]) -> None:
        self._link_command_sink = sink

    def add_config_listener(self, listener: Callable[[RepeaterConfig], None]) -> None:
        self._config.add_listener(listener)

    def _clip_duration(self, clip: str) -> Optional[float]:
        if self.renderer is None:
            return None
        return self.renderer.cached_duration(clip, self.controller.config)

    # --- status pubsub ---

    def snapshot(self) -> StatusSnapshot:
        now = self._clock()
        tot_remaining, hang_remaining, id_due_in = self.controller.timers(now)
        return StatusSnapshot(
            state=self.controller.state,
            ptt_active=self.ptt_active,
            cos_active=self.cos_active,
            ctcss_hz=self.ctcss_hz,
            linked_nodes=sorted(self._links.nodes),
            last_clip=self.last_clip,
            timestamp=now,
            transmitter_enabled=self.controller.config.transmitter_enabled,
            locked_out=self.controller.locked_out,
            net_active=self.net_active,
            gmrs_mode=self._config.saved.gmrs_mode,
            callsign=self._config.saved.callsign,
            tot_remaining=tot_remaining,
            hang_remaining=hang_remaining,
            id_due_in=id_due_in,
        )

    def subscribe(self) -> "asyncio.Queue[StatusSnapshot]":
        queue: "asyncio.Queue[StatusSnapshot]" = asyncio.Queue(maxsize=1)
        self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: "asyncio.Queue[StatusSnapshot]") -> None:
        self._subscribers.discard(queue)

    @staticmethod
    def _quantize_timer(seconds: Optional[float]) -> Optional[int]:
        """Bucket timer displays to 0.25 s so idle ticks do not spam /ws/status."""
        if seconds is None:
            return None
        return round(seconds * 4)

    def _status_fingerprint(self, snapshot: StatusSnapshot) -> tuple:
        return (
            snapshot.state,
            snapshot.ptt_active,
            snapshot.cos_active,
            snapshot.ctcss_hz,
            tuple(snapshot.linked_nodes),
            snapshot.last_clip,
            snapshot.transmitter_enabled,
            snapshot.locked_out,
            snapshot.net_active,
            snapshot.gmrs_mode,
            snapshot.callsign,
            self._quantize_timer(snapshot.tot_remaining),
            self._quantize_timer(snapshot.hang_remaining),
            self._quantize_timer(snapshot.id_due_in),
        )

    def _notify(self, *, force: bool = False) -> None:
        # Tick runs every 50 ms; only push when operators would see a change.
        snapshot = self.snapshot()
        fingerprint = self._status_fingerprint(snapshot)
        if not force and fingerprint == self._last_status_fp:
            return
        self._last_status_fp = fingerprint
        for queue in self._subscribers:
            if queue.full():
                queue.get_nowait()
                queue.task_done()
            queue.put_nowait(snapshot)

    def notify_status(self) -> None:
        """Push a fresh /ws/status frame (gpio / link-radio side channels use this)."""
        self._notify(force=True)

    # --- controller command loop (orchestration) ---

    def _apply_commands(self, commands: list[ControllerCommand]) -> None:
        now = self._wall_clock().timestamp()
        actions: list[Union[RunAction, CodedCommand, DialPatch, HangupPatch, MailboxCommand]] = []
        for command in commands:
            if isinstance(command, AssertPTT):
                if command.active != self.ptt_active:
                    log_event(
                        _logger, logging.INFO, "ptt.commanded", f"transmitter {'keyed' if command.active else 'unkeyed'} by the controller",
                        active=command.active, state=self.controller.state, facts_in_text=False,
                    )
                if self.activity is not None and command.active != self.ptt_active:
                    self.activity.ptt_changed(command.active, now)
                self.ptt_active = command.active
                if self.audio_output is not None:
                    self.audio_output.set_ptt(command.active)
            elif isinstance(command, PlayAudio):
                self.last_clip = command.clip
                if self.activity is not None:
                    self.activity.clip_played(command.clip, now)
                if self.audio_output is not None:
                    self.audio_output.play(command.clip)
                if command.on_linked_radio and self.link_radio_play is not None:
                    self.link_radio_play(command.clip)
            elif isinstance(command, SendLinkCommand):
                if self._config.saved.gmrs_mode:
                    _logger.warning("link command %r ignored: linking is off in GMRS mode", command.command)
                else:
                    self._link_command_sink(command)
            elif isinstance(command, (RunAction, CodedCommand, DialPatch, HangupPatch, MailboxCommand)):
                actions.append(command)
        filtered = self.controller.kerchunks_filtered
        if filtered > self._kerchunks_filtered and self.activity is not None:
            self.activity.kerchunk_filtered(now)
        self._kerchunks_filtered = filtered
        locked_out = self.controller.locked_out
        if locked_out != self._locked_out:
            self._locked_out = locked_out
            if locked_out and self.activity is not None:
                self.activity.locked_out(now)
            if self.lockout_hook is not None:
                self.lockout_hook(locked_out)
        state = self.controller.state
        if state != self._last_state:
            if self.activity is not None:
                self.activity.state_changed(self._last_state, state, now)
            self._last_state = state
        repeating = self.repeating
        if repeating != self._repeating:
            self._repeating = repeating
            if self.audio_output is not None:
                self.audio_output.set_repeating(repeating)
        self._notify()
        # After the state bookkeeping above, since actions can change config
        # (and so re-enter this method).
        for action in actions:
            if isinstance(action, RunAction):
                self._run_action(action)
            elif isinstance(action, CodedCommand):
                self._run_coded(action)
            elif isinstance(action, MailboxCommand):
                self._programming.run_mailbox(action)
            else:
                self._patch.run_command(action)

    def _run_coded(self, coded: CodedCommand) -> None:
        self._programming.run_coded(coded)

    def _run_patch_command(self, command: Union[DialPatch, HangupPatch]) -> None:
        self._patch.run_command(command)

    def begin_patch(self) -> None:
        self._patch.begin()

    def end_patch(self) -> None:
        self._patch.end()

    @property
    def locked_out(self) -> bool:
        """The stuck-carrier lockout is engaged (the controller's own flag)."""
        return self.controller.locked_out

    def clear_lockout(self) -> None:
        self._apply_commands(self.controller.clear_lockout(self._clock()))

    def run_macro(self, pattern: str, source: str) -> bool:
        return self._programming.run_macro(pattern, source)

    def _run_action(self, action: RunAction) -> None:
        self._programming.run_action(action)

    def speak(self, clip: str, *, on_linked_radio: bool = False) -> None:
        self._programming.speak(clip, on_linked_radio=on_linked_radio)

    def weather_summary_text(self) -> str:
        return self._weather.summary_text()

    def handle_audio_events(self, events: list[ControllerEvent]) -> None:
        """Carrier / CTCSS / DTMF detected by the live audio engine."""
        commands: list[ControllerCommand] = []
        config = self.config
        for event in events:
            access_denied = False
            denied_strength: Optional[CtcssStrengthSnapshot] = None
            if isinstance(event, COSChanged):
                if event.active:
                    access_denied = (
                        config.require_ctcss_hz is not None
                        and config.transmitter_enabled
                        and not self.controller.local_access_granted
                    )
                    denied_strength = event.ctcss_strength
                self.cos_active = event.active
            elif isinstance(event, CTCSSChanged):
                self.ctcss_hz = event.tone_hz
            elif isinstance(event, DTMFDigit):
                # That a digit arrived, never which: DTMF can be a PIN or a code, and no log should hold it.
                log_event(_logger, logging.INFO, "dtmf.digit_received", "DTMF digit received")
                self._pass_digit_to_call(event.digit)
            commands += self.controller.handle_event(event, self._clock())
            if access_denied:
                strength = denied_strength or CtcssStrengthSnapshot(
                    required_tone_hz=config.require_ctcss_hz,
                    required_tone_magnitude=None,
                    strongest_sub300_hz=None,
                    strongest_sub300_magnitude=None,
                    decoded_ctcss_hz=self.ctcss_hz,
                )
                required = strength.required_tone_hz or config.require_ctcss_hz
                measured = strength.required_tone_magnitude
                measured_text = f"{measured:.3f}" if measured is not None else "—"
                log_event(
                    logging.getLogger("moreopenrepeater.receiver"),
                    logging.INFO,
                    "receiver.access_denied",
                    f"carrier without access: tone required {required:g} Hz, measured {measured_text}",
                    **ctcss_strength_log_fields(strength=strength),
                    facts_in_text=False,
                )
        self._apply_commands(commands)

    def tick(self) -> None:
        self._apply_commands(self.controller.tick(self._clock()))

    def simulate_cos(self, active: bool) -> None:
        _logger.info("simulate_cos(active=%s)", active)
        self.cos_active = active
        self._apply_commands(self.controller.handle_event(COSChanged(active=active), self._clock()))

    def simulate_ctcss(self, tone_hz: Optional[float]) -> None:
        _logger.info("simulate_ctcss(tone_hz=%s)", tone_hz)
        self.ctcss_hz = tone_hz
        self._apply_commands(self.controller.handle_event(CTCSSChanged(tone_hz=tone_hz), self._clock()))

    def simulate_dtmf(self, digit: str) -> None:
        _logger.info("simulate_dtmf")  # not the digit: see dtmf.digit_received
        self._pass_digit_to_call(digit)
        self._apply_commands(self.controller.handle_event(DTMFDigit(digit=digit), self._clock()))

    def _pass_digit_to_call(self, digit: str) -> None:
        self._patch.pass_digit(digit)

    def simulate_remote_keyed(self, node_id: str, keyed: bool) -> None:
        self._links.simulate_remote_keyed(node_id, keyed)

    def handle_link_event(self, event: ControllerEvent) -> None:
        self._links.handle_event(event)

    def link_event(self, event: ControllerEvent) -> None:
        """What the AllStar link service reports (the API's view of `handle_link_event`)."""
        self._links.handle_event(event)

    def link_sync(self, nodes: dict[str, bool]) -> None:
        """The whole current link picture, {node: keyed}; see `LinkSupport.sync`."""
        self._links.sync(nodes)

    def link_radio_keyed(self, keyed: bool) -> None:
        self._links.radio_keyed(keyed)

    def update_config(self, **overrides: object) -> RepeaterConfig:
        return self._config.update(**overrides)

    async def change_config(self, **overrides: object) -> RepeaterConfig:
        return self._config.update(**overrides)

    def attach_log_hub(self, hub: object) -> None:
        """Nothing to do: in process, the core's lines are already logged into the API's hub."""

    def remote_audio_monitor(self, device: str) -> None:
        """In process the audio engine's own monitor serves the listeners; there is no remote one."""
        return None

    def remote_activity_store(self) -> None:
        """In process the activity is recorded by the API's own recorder; there is no remote one."""
        return None

    def sync_net_state(self, active: bool) -> None:
        self.set_net_active(active)

    def register_macro_handler(self, family: str, handler: Callable) -> None:
        if family == "weather":
            return  # in process the weather action reads this service's own weather state; nothing to hook
        hooks = {
            "net": "net_hook", "homeassistant": "homeassistant_hook", "metar": "metar_hook",
            "sensor": "sensor_hook", "mailbox": "mailbox_hook", "aprs": "aprs_summary", "audit": "audit_hook",
        }
        if family not in hooks:
            raise ValueError(f"not a macro family: {family}")
        setattr(self._programming, hooks[family], handler)

    async def recent_link_events(self, limit: int = 50) -> list[dict]:
        return self.links.recent_events(limit)

    async def command(self, name: str, **params: object) -> None:
        """The same commands a remote core takes, applied in process."""
        handlers = {
            "clear_lockout": self.clear_lockout,
            "set_net_active": self.set_net_active,
            "simulate_cos": self.simulate_cos,
            "simulate_ctcss": self.simulate_ctcss,
            "simulate_dtmf": self.simulate_dtmf,
            "simulate_remote_keyed": self.simulate_remote_keyed,
            "add_macro": lambda macro: self.add_macro(Macro(**macro)),
            "delete_macro": self.delete_macro,
            "save_announcement": lambda announcement: self.save_announcement(Announcement(**announcement)),
            "delete_announcement": self.delete_announcement,
            "import_snapshot": lambda snapshot: self.import_snapshot(snapshot),
        }
        handler = handlers.get(name)
        if handler is None:
            raise CommandRefused("command.unknown", f"not a command: {name}")
        handler(**params)

    def _apply_config(self, saved: RepeaterConfig, persist: bool = False) -> None:
        self._config.apply(saved, persist=persist)

    def list_macros(self) -> list[Macro]:
        return self._programming.list_macros()

    def add_macro(self, macro: Macro) -> list[Macro]:
        return self._programming.add_macro(macro)

    def delete_macro(self, pattern: str) -> list[Macro]:
        return self._programming.delete_macro(pattern)

    def list_announcements(self) -> list[Announcement]:
        return self._programming.list_announcements()

    def next_announcement_run(self, announcement_id: str) -> Optional[datetime]:
        return self._programming.next_announcement_run(announcement_id)

    def save_announcement(self, announcement: Announcement) -> Announcement:
        return self._programming.save_announcement(announcement)

    def delete_announcement(self, announcement_id: str) -> None:
        self._programming.delete_announcement(announcement_id)

    def announcement_clip(self, announcement: Announcement) -> str:
        return self._programming.announcement_clip(announcement)

    def due_announcements(self) -> list[tuple[str, bool]]:
        return self._programming.due_announcements()

    def due_announcement_clips(self) -> list[str]:
        return self._programming.due_announcement_clips()

    def queue_announcement(self, clip: str, *, on_linked_radio: bool = False, priority: int = PRIORITY_NORMAL) -> bool:
        return self._programming.queue_announcement(clip, on_linked_radio=on_linked_radio, priority=priority)

    def weather_polled(self, geojson: dict, announce: bool = True) -> list[str]:
        return self._weather.polled(geojson, announce=announce)

    def weather_poll_failed(self, error: str) -> None:
        self._weather.poll_failed(error)

    def weather_alert_clip(self, alert: WeatherAlert) -> str:
        return self._weather.alert_clip(alert)

    def weather_schedule_due(self) -> bool:
        return self._weather.take_due_schedule()

    def scheduled_weather_text(self) -> Optional[str]:
        return self._weather.scheduled_text()

    def next_weather_schedule_run(self) -> Optional[datetime]:
        return self._weather.next_schedule_run()

    def defer_announcement(self, clip: str, *, on_linked_radio: bool = False) -> None:
        self._programming.defer_announcement(clip, on_linked_radio=on_linked_radio)


    def export_snapshot(self) -> dict:
        return self._config.export_snapshot()

    def import_snapshot(self, data: dict) -> None:
        self._config.import_snapshot(data)

    def _config_changed(self) -> None:
        self._config.changed()

    def _persist(self) -> None:
        self._config.persist()
