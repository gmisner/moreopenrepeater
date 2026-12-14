"""Runs a link radio: a second radio, on its own sound device, linking the
repeater to a far station (another repeater's input, or a simplex link).

    repeater user --> repeater RX --+--> repeater TX
                                    +--> link radio TX --> far station
    far station --> link radio RX ----> repeater TX (as a remote key-up)

  - The link radio has its own `AudioEngine`: its own COS (VOX, CTCSS, a
    Pi header pin or a second CM108) and its own PTT (a Pi header pin or a
    second CM108).
  - Audio crosses between the two engines through a pair of `LinkAudio`
    buffers, moved every 20 ms on the event loop.
  - The far end keys the repeater like a linked node
    (`CoreHandle.link_radio_keyed`): link courtesy tone, shared timeout.
  - `controller.link_radio` decides when the link transmitter keys, and
    when it sends its timeout tone, courtesy tone and ID.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import Callable, Optional

import numpy as np

from audio_io.capture import capture_input
from audio_io.cm108 import CM108Interface
from audio_io.engine import GLITCH_COUNTERS, AudioEngine
from audio_io.patch import LinkAudio
from audio_io.pi_gpio import GpioLine, open_header_pin
from audio_io.processor import AudioProcessor, ProcessorSettings
from audio_io.serial_lines import open_serial_line
from controller.events import COSChanged
from controller.link_radio import LinkIdle, LinkPlay, LinkPTT, LinkRadioController, LinkRadioSettings
from controller.state_machine import RepeaterConfig
from playout.renderer import TTS_PREFIX, ClipRenderer, UnknownClipError
from playout.tts import TTSError

from contracts import new_id

from observability import current_cycle, log_event

from .audio_diagnostics_store import AudioDiagnosticsStore
from .audio_devices import resolve_audio_device
from .boards import run_amixer
from .host_hardware import header_pin_reason, missing_link_interface, serial_port_reason
from .link_keyups import LinkKeyupLog
from .mixer import apply_saved_levels
from .supervise import LoopGuard
from .tx_limit import link_radio_transmit_limit
from .service.core_handle import CoreHandle

_logger = logging.getLogger("moreopenrepeater.link_radio")

BLOCK_SECONDS = 0.02
UPDATE_SECONDS = 0.05
# The pump above runs on the event loop, which can stall for 100 ms or more on a small Pi. This many 20 ms blocks
# (200 ms) ride out a stall; the default of 3 threw away speech whenever the loop ran late.
BRIDGE_RADIO_BLOCKS = 10
STREAM_RECOVER_COOLDOWN = 5.0  # match live_audio: avoid restart thrash while USB is still gone
_RESTART_FIELDS = (
    "link_radio_enabled", "link_radio_input_device", "link_radio_output_device", "link_radio_cos",
    "link_radio_cos_polarity", "link_radio_cos_gpio_pin", "link_radio_ptt", "link_radio_ptt_gpio_pin",
    "link_radio_ptt_polarity", "link_radio_cos_serial_device", "link_radio_cos_serial_line",
    "link_radio_ptt_serial_device", "link_radio_ptt_serial_line",
    "audio_enabled", "audio_input_device", "audio_output_device", "cos_source", "cos_gpio_pin", "ptt_output",
    "ptt_gpio_pin", "monitor_enabled", "monitor_input_device", "monitor_squelch", "monitor_gpio_pin",
    "cos_serial_device", "cos_serial_line", "ptt_serial_device", "ptt_serial_line",
)


def _serial_key(device: str, line: str) -> tuple[str, str]:
    return os.path.realpath(device), line


def setup_problem(config: RepeaterConfig, cm108: Optional[CM108Interface]) -> Optional[str]:
    """Why these settings can't run the linked radio, or None."""
    if not config.audio_enabled:
        return "The linked radio needs the repeater's live audio turned on."
    if config.link_radio_input_device == config.audio_input_device:
        return "The linked radio needs its own input device, not the repeater's receiver."
    if config.link_radio_output_device == config.audio_output_device:
        return "The linked radio needs its own output device, not the repeater's transmitter."
    if config.monitor_enabled and config.link_radio_input_device == config.monitor_input_device:
        return "The linked radio's input device is the monitor receiver's."
    taken = {}
    if config.cos_source == "gpio":
        taken[config.cos_gpio_pin] = "the repeater's COS pin"
    if config.ptt_output == "gpio":
        taken[config.ptt_gpio_pin] = "the repeater's PTT pin"
    if config.monitor_enabled and config.monitor_squelch == "gpio":
        taken[config.monitor_gpio_pin] = "the monitor receiver's squelch pin"
    pins = []
    if config.link_radio_cos == "gpio":
        pins.append(config.link_radio_cos_gpio_pin)
    if config.link_radio_ptt == "gpio":
        pins.append(config.link_radio_ptt_gpio_pin)
    if len(pins) == 2 and pins[0] == pins[1]:
        return f"The linked radio's PTT and COS can't both use GPIO{pins[0]}."
    for pin in pins:
        if pin in taken:
            return f"GPIO{pin} is already {taken[pin]}."
    taken_lines = {}
    if config.cos_source == "serial":
        taken_lines[_serial_key(config.cos_serial_device, config.cos_serial_line)] = "the repeater's COS"
    if config.ptt_output == "serial":
        taken_lines[_serial_key(config.ptt_serial_device, config.ptt_serial_line)] = "the repeater's PTT"
    for role, kind, device, line in (
        ("COS", config.link_radio_cos, config.link_radio_cos_serial_device, config.link_radio_cos_serial_line),
        ("PTT", config.link_radio_ptt, config.link_radio_ptt_serial_device, config.link_radio_ptt_serial_line),
    ):
        if kind != "serial":
            continue
        if not device:
            return f"The linked radio's {role} is set to a serial port, but no serial port is chosen."
        if _serial_key(device, line) in taken_lines:
            return f"{line.upper()} on {device} is already {taken_lines[_serial_key(device, line)]}."
    if cm108 is None and "cm108" in (config.link_radio_cos, config.link_radio_ptt):
        return missing_link_interface()
    return None


class LinkRadio:
    def __init__(
        self,
        service: CoreHandle,
        renderer: ClipRenderer,
        sending: Callable[[], bool],
        attach_port: Callable[[Optional[LinkAudio]], None],
        find_cm108: Callable[[], Optional[CM108Interface]] = lambda: None,
        engine_factory: Callable[..., AudioEngine] = AudioEngine,
        open_pin: Callable[..., GpioLine] = open_header_pin,
        clock: Callable[[], float] = lambda: asyncio.get_running_loop().time(),
        monotonic: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], float] = time.time,
        open_serial: Callable[..., GpioLine] = open_serial_line,
        run_mixer: Callable[..., object] = run_amixer,
        capture_input: Callable[..., tuple[np.ndarray, int]] = capture_input,
        diagnostics_store: Optional[AudioDiagnosticsStore] = None,
    ) -> None:
        """`sending()`: the repeater is repeating a local user right now.
        `attach_port` hands the repeater's half of the audio crossing to
        its engine (`LiveAudio.set_port`)."""
        self._service = service
        self._capture_input = capture_input
        self._sampling = False
        self._closed = False
        self._renderer = renderer
        self._sending = sending
        self._attach_port = attach_port
        self._find_cm108 = find_cm108
        self._cm108: Optional[CM108Interface] = None
        self._cm108_looked = False
        self._engine_factory = engine_factory
        self._open_pin = open_pin
        self._open_serial = open_serial
        self._run_mixer = run_mixer
        self._clock = clock
        self._monotonic = monotonic
        self._wall_clock = wall_clock
        self._keyups = LinkKeyupLog()
        self._pins: list[GpioLine] = []
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._applied: Optional[RepeaterConfig] = None
        self.engine: Optional[AudioEngine] = None
        self.error: Optional[str] = None
        self.controller = LinkRadioController()
        self.receiving = False
        # Repeater side (in the repeater's engine) and link side (in this engine).
        self._repeater_side: Optional[LinkAudio] = None
        self._link_side: Optional[LinkAudio] = None
        self._last_stream_recover = float("-inf")
        # How often the audio stream died and was restarted since the core started: the evidence that a drop happened.
        # (How often the link keyed, and when last, comes from the key-up history, so the two cannot disagree.)
        self._diagnostics_store = diagnostics_store
        self._stream_restarts = 0
        # When to try opening the audio again after it would not open (a USB card that has not come back yet).
        self._retry_at: Optional[float] = None
        self._pushed: Optional[tuple] = None
        self._ptt_commanded = False
        self._ptt_correlation_id: Optional[str] = None

    def attach(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop
        if self._diagnostics_store is not None:
            self._diagnostics_store.attach_loop(loop)
        self._service.add_config_listener(self.apply_config)
        self.apply_config(self._service.config)

    def shutdown(self) -> None:
        self._closed = True
        self._stop()
        if self._diagnostics_store is not None:
            self._diagnostics_store.flush()

    def progress(self) -> Optional[float]:
        """When the engine last handled a block (time.monotonic()), or None while it isn't running."""
        engine = self.engine
        return engine.last_block_at if engine is not None and engine.running else None

    def release_ptt(self) -> None:
        """Unkey the link radio's transmitter directly, from any thread, without
        going through the controller: for when the service is about to be killed."""
        engine = self.engine
        if engine is not None:
            engine.release_ptt()

    def apply_config(self, config: RepeaterConfig) -> None:
        previous, self._applied = self._applied, config
        self.controller.settings = LinkRadioSettings(
            timeout=config.link_radio_timeout,
            courtesy_tone=config.link_radio_courtesy_tone,
            id_interval=config.id_interval,
            idle_off=config.remote_base_idle_minutes * 60 if config.link_radio_mode == "remote_base" else 0.0,
            # Main controller already mirrors station ID onto this TX.
            auto_id=not config.id_on_linked_radio,
        )
        if previous is None or any(getattr(previous, f) != getattr(config, f) for f in _RESTART_FIELDS):
            self._stop()
            if config.link_radio_enabled:
                self._start(config)
            self._maybe_notify()
        elif self.engine is not None:
            settings = self.engine.processor.settings
            settings.vox_threshold_db = config.link_radio_vox_threshold_db
            settings.tx_gain_db = config.link_radio_tx_gain_db
            settings.tx_ctcss_hz = config.link_radio_tx_ctcss_hz
            settings.tx_ctcss_level_db = config.link_radio_tx_ctcss_level_db
            settings.squelch_tail_ms = config.link_radio_squelch_tail_ms
            settings.tx_delay_ms = config.link_radio_tx_delay_ms
            settings.dtmf_mute = config.dtmf_mute
            self.engine.set_max_transmit_seconds(link_radio_transmit_limit(config))

    def status(self) -> dict:
        config = self._service.config
        engine = self.engine
        return {
            "enabled": config.link_radio_enabled,
            "running": engine is not None and engine.running,
            "error": self.error,
            "name": config.link_radio_name,
            "mode": config.link_radio_mode,
            "rx_level_db": engine.processor.rx_level_db if engine else -120.0,
            "receiving": self.receiving,
            "transmitting": engine.transmitting if engine else False,
            "timed_out": self.controller.timed_out,
            "id_owed": self.controller.id_owed,
            "sample_rate": self._renderer.sample_rate,
            "device_sample_rate": engine.device_sample_rate if engine else None,
            **self._glitch_counts(engine),
            "stream_restarted_seconds_ago": (
                self._monotonic() - self._last_stream_recover if self._last_stream_recover != float("-inf") else None
            ),
            "stream_restarts": self._stream_restart_total(),
            "ptt_keyed_count": self._keyups.count,
            "ptt_last_keyed_seconds_ago": (
                self._monotonic() - last_keyed if (last_keyed := self._keyups.last_started()) is not None else None
            ),
            "crossing": self._crossing(),
            "keyups": self._keyups.snapshot(),
            "utc_offset_minutes": (time.localtime().tm_gmtoff or 0) // 60,
        }

    def _glitch_counts(self, engine: Optional[AudioEngine]) -> dict[str, int]:
        if self._diagnostics_store is not None:
            return self._diagnostics_store.glitch_counts("linked_radio", engine)
        return engine.glitch_counts() if engine else dict.fromkeys(GLITCH_COUNTERS, 0)

    def _stream_restart_total(self) -> int:
        if self._diagnostics_store is not None:
            return self._diagnostics_store.stream_restarts("linked_radio")
        return self._stream_restarts

    def _crossing(self) -> Optional[dict]:
        """Each direction between the two engines: blocks waiting for the pump and blocks it was too late for on
        the sending side, then audio queued and dropped for running long on the receiving side."""
        repeater, link = self._repeater_side, self._link_side
        if repeater is None or link is None:
            return None
        if self._diagnostics_store is not None:
            return self._diagnostics_store.crossing(repeater, link, now=self._monotonic())
        repeater_stats, link_stats = repeater.stats(), link.stats()
        now = self._monotonic()

        def direction(source: dict, sink: dict) -> dict:
            last = source["radio_last_moved_at"]
            return {
                "waiting_blocks": source["radio_blocks_waiting"],
                "overwritten_blocks": source["radio_blocks_overwritten"],
                "moved_blocks": source["radio_blocks_moved"],
                "last_moved_seconds_ago": now - last if last is not None else None,
                "queued_ms": sink["phone_ms_queued"],
                "dropped_ms": sink["phone_ms_dropped"],
                "played_ms": sink["phone_ms_played"],
            }

        return {
            "repeater_to_link": direction(repeater_stats, link_stats),
            "link_to_repeater": direction(link_stats, repeater_stats),
        }

    async def run(self) -> None:
        """Moves audio across every 20 ms and updates the transmitter."""
        guard = LoopGuard("link radio audio pump", _logger)
        last_update = 0.0
        while True:
            await asyncio.sleep(BLOCK_SECONDS)
            try:
                self.pump()
                now = self._clock()
                if now - last_update >= UPDATE_SECONDS:
                    last_update = now
                    self.update(now)
                    self._stage_diagnostics()
                self._retry_if_due()
            except Exception as error:  # noqa: BLE001 - one bad pass must not end the pump for good
                guard.failed(error)
            else:
                guard.ok()

    def pump(self) -> None:
        repeater, link = self._repeater_side, self._link_side
        if repeater is None or link is None:
            return
        now = self._monotonic()
        engine = self.engine
        self._keyups.tick(engine is not None and engine.transmitting, now, self._wall_clock())
        while (block := repeater.take_radio()) is not None:
            if block.size:
                self._keyups.voice(float(np.max(np.abs(block))), now)
            link.add_phone(block)
        while (block := link.take_radio()) is not None:
            repeater.add_phone(block)

    def _retry_if_due(self) -> None:
        """Open the audio again once its wait is up, if it still should be on. A linked radio that lost its USB card
        and failed to reopen it used to stay off until someone saved its settings."""
        if self._retry_at is None or self._monotonic() < self._retry_at:
            return
        self._retry_at = None
        config = self._applied
        if config is None or not config.link_radio_enabled or self.engine is not None:
            return
        log_event(
            _logger, logging.INFO, "audio.restarting", "trying the linked radio audio again after it would not open",
            target="link_radio", facts_in_text=False,
        )
        self._start(config)

    def update(self, now: float) -> None:
        engine = self.engine
        if engine is None:
            return
        idle = False
        for command in self.controller.update(now, self._sending(), self.receiving):
            if isinstance(command, LinkPTT):
                correlation_id = self._correlation_for_link_ptt(command.active)
                engine.stage_ptt_correlation(correlation_id)
                engine.processor.set_ptt(command.active)
                self._log_link_ptt_commanded(command.active, correlation_id)
            elif isinstance(command, LinkPlay):
                self._play(engine, command.clip)
            elif isinstance(command, LinkIdle):
                idle = True
        if idle:
            _logger.info("remote base idle; turning it off")
            self._service.update_config(link_radio_enabled=False)
            self._service.speak(TTS_PREFIX + "Remote base off.")
        self._maybe_notify()

    def _correlation_for_link_ptt(self, keying: bool) -> Optional[str]:
        """A stable id for one link key-up: the repeater's activity cycle when there is one, else a fresh id."""
        if keying:
            self._ptt_correlation_id = current_cycle() or new_id()
            return self._ptt_correlation_id
        correlation_id = self._ptt_correlation_id
        self._ptt_correlation_id = None
        return correlation_id

    def _log_link_ptt_commanded(self, active: bool, correlation_id: Optional[str]) -> None:
        """Log the controller keying or releasing the linked radio. The key-up history (`LinkKeyupLog`) counts what the
        transmitter did; this is the record of what was asked of it."""
        if active == self._ptt_commanded:
            return
        self._ptt_commanded = active
        common = dict(target="link_radio", active=active, phase="commanded")
        if active:
            log_event(
                _logger, logging.INFO, "link_ptt.keyed", "linked radio keyed",
                correlation_id=correlation_id, facts_in_text=False, **common,
            )
            return
        log_event(
            _logger, logging.INFO, "link_ptt.released", "linked radio released",
            correlation_id=correlation_id, facts_in_text=False, **common,
        )

    def test_ptt(self, seconds: float = 2.0) -> None:
        """Key the linked radio's hardware PTT for a short wiring check."""
        config = self._service.config
        if not config.link_radio_enabled:
            raise RuntimeError("Turn on the linked radio first")
        if config.link_radio_ptt == "none":
            raise RuntimeError("Linked radio PTT is set to nothing (the radio's own VOX)")
        if not config.audio_enabled:
            raise RuntimeError("Turn on live audio first")
        engine = self.engine
        if engine is None or not engine.running:
            raise RuntimeError(self.error or "Linked radio audio isn't running")
        engine.pulse_ptt(seconds)

    async def sample_raw_rx(self, seconds: float) -> tuple[np.ndarray, int]:
        """Release the linked radio's engine, record `seconds` straight from its input card, then reopen it.

        The link is down while it runs, so it refuses while the linked radio is transmitting.
        """
        config = self._applied
        if config is None or not self._service.config.link_radio_enabled:
            raise RuntimeError("Turn on the linked radio first")
        engine = self.engine
        if engine is None or not engine.running:
            raise RuntimeError(self.error or "Linked radio audio isn't running")
        if self._sampling:
            raise RuntimeError("A receive sample is already running")
        if engine.transmitting:
            raise RuntimeError("The linked radio is transmitting; try again when it's idle")
        self._sampling = True
        try:
            engine.release_ptt()
            self._stop()
            device = resolve_audio_device(config.link_radio_input_device or None) or None
            future = asyncio.get_running_loop().run_in_executor(
                None, self._capture_input, device, seconds, self._renderer.sample_rate
            )
            try:
                return await asyncio.shield(future)
            except Exception as error:  # PortAudio raises its own error types
                raise RuntimeError(f"couldn't record from the linked radio's input: {error}") from error
            finally:
                if not future.done():
                    await asyncio.wait({future})  # the card must be free before the engine reopens
        finally:
            self._sampling = False
            if not self._closed and self.engine is None and self._applied is not None and self._applied.link_radio_enabled:
                self._start(self._applied)
            self._maybe_notify()

    def play_clip(self, clip: str) -> None:
        """Play `clip` on the Linked Radio TX (announcements marked on_linked_radio).

        No-op when the link isn't running or the far end is keyed — never transmit
        over the far end. A playing clip keys the transmitter by itself.
        """
        engine = self.engine
        if engine is None:
            return
        if self.receiving:
            _logger.info("skipping linked-radio announcement %s: far end is keyed", clip)
            return
        self.controller.note_transmission(self._clock())
        self._play(engine, clip)

    # -- internals ------------------------------------------------------------

    def _play(self, engine: AudioEngine, clip: str) -> None:
        config = self._service.config
        samples = self._renderer.cached_samples(clip, config)
        if samples is not None:
            engine.processor.play(samples)
        elif self._loop is not None:
            self._loop.run_in_executor(None, self._render_and_play, engine, clip, config)

    def _render_and_play(self, engine: AudioEngine, clip: str, config: RepeaterConfig) -> None:
        try:
            engine.processor.play(self._renderer.render(clip, config))
        except (UnknownClipError, TTSError):
            _logger.exception("couldn't render %s for the linked radio", clip)

    def _on_events(self, events) -> None:
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._handle_events, events)

    def _handle_events(self, events) -> None:
        for event in events:
            if isinstance(event, COSChanged) and event.active != self.receiving and self.engine is not None:
                self._set_receiving(event.active)

    def _set_receiving(self, receiving: bool) -> None:
        self.receiving = receiving
        self._service.link_radio_keyed(receiving)
        self._maybe_notify()

    def _discrete(self) -> tuple:
        engine = self.engine
        return (
            self._service.config.link_radio_enabled,
            engine is not None and engine.running,
            self.error,
            self.receiving,
            bool(engine.transmitting) if engine else False,
            self.controller.timed_out,
        )

    def _maybe_notify(self) -> None:
        key = self._discrete()
        if key == self._pushed:
            return
        self._pushed = key
        self._service.notify_status()

    @property
    def cm108(self) -> Optional[CM108Interface]:
        return self._cm108

    def _cm108_interface(self) -> Optional[CM108Interface]:
        if not self._cm108_looked:
            self._cm108_looked = True
            self._cm108 = self._find_cm108()
        return self._cm108

    def _on_stream_dead(self) -> None:
        """PortAudio stream went inactive (USB audio drop). Restart on the loop thread."""
        if self._loop is None:
            return
        self._loop.call_soon_threadsafe(self._recover_engine)

    def _recover_engine(self) -> None:
        """Same path as a config restart: stop, then start and re-resolve devices."""
        config = self._applied
        if config is None or not config.link_radio_enabled:
            self._stop()
            return
        now = self._monotonic()
        if now - self._last_stream_recover < STREAM_RECOVER_COOLDOWN:
            self._stop()
            self.error = "linked radio audio stream died (USB unplug or device reset)"
            self._retry_at = now + STREAM_RECOVER_COOLDOWN
            log_event(
                _logger, logging.WARNING, "audio.restart_deferred", "linked radio audio stream died again too soon; not restarting yet",
                target="link_radio", facts_in_text=False,
            )
            return
        self._last_stream_recover = now
        if self._diagnostics_store is not None:
            self._diagnostics_store.note_stream_restart("linked_radio")
        else:
            self._stream_restarts += 1
        log_event(
            _logger, logging.INFO, "audio.restarting", "restarting linked radio audio after the stream died", target="link_radio",
            facts_in_text=False,
        )
        self._stop()
        self._start(config)

    def _start(self, config: RepeaterConfig) -> None:
        wants_cm108 = "cm108" in (config.link_radio_cos, config.link_radio_ptt)
        cm108 = self._cm108_interface() if wants_cm108 else None
        problem = setup_problem(config, cm108)
        if problem:
            self.error = problem
            return
        ptt_output = cm108.set_ptt if cm108 is not None and config.link_radio_ptt == "cm108" else None
        cos_input = cm108.read_cos if cm108 is not None and config.link_radio_cos == "cm108" else None
        if cm108 is not None:
            cm108.cos_active_low = config.link_radio_cos_polarity == "low"
        ptt_low, cos_low = config.link_radio_ptt_polarity == "low", config.link_radio_cos_polarity == "low"
        try:
            if config.link_radio_ptt == "gpio":
                ptt_output = self._claim_pin(config.link_radio_ptt_gpio_pin, "PTT", output=True, active_low=ptt_low).write
            elif config.link_radio_ptt == "serial":
                ptt_output = self._claim_serial(
                    config.link_radio_ptt_serial_device, config.link_radio_ptt_serial_line, "PTT", output=True, active_low=ptt_low
                ).write
            if config.link_radio_cos == "gpio":
                cos_input = self._claim_pin(config.link_radio_cos_gpio_pin, "COS", output=False, active_low=cos_low).read
            elif config.link_radio_cos == "serial":
                cos_input = self._claim_serial(
                    config.link_radio_cos_serial_device, config.link_radio_cos_serial_line, "COS", output=False, active_low=cos_low
                ).read
        except OSError as error:
            self._release_pins()
            self.error = str(error)
            _logger.error("%s", self.error)
            return
        rate = self._renderer.sample_rate
        processor = AudioProcessor(
            ProcessorSettings(
                sample_rate=rate,
                cos_source="external" if config.link_radio_cos in ("cm108", "gpio", "serial") else config.link_radio_cos,
                vox_threshold_db=config.link_radio_vox_threshold_db,
                tx_gain_db=config.link_radio_tx_gain_db,
                tx_ctcss_hz=config.link_radio_tx_ctcss_hz,
                tx_ctcss_level_db=config.link_radio_tx_ctcss_level_db,
                squelch_tail_ms=config.link_radio_squelch_tail_ms,
                tx_delay_ms=config.link_radio_tx_delay_ms,
                dtmf_mute=config.dtmf_mute,
                local_repeat=False,
            )
        )
        self._link_side = LinkAudio(rate, BRIDGE_RADIO_BLOCKS, clock=self._monotonic)
        self._repeater_side = LinkAudio(rate, BRIDGE_RADIO_BLOCKS, clock=self._monotonic)
        # Always "repeating", so the far end goes to the repeater whenever its COS is open.
        processor.set_repeating(True)
        processor.set_link(self._link_side)
        input_device = resolve_audio_device(config.link_radio_input_device or None)
        output_device = resolve_audio_device(config.link_radio_output_device or None)
        engine = self._engine_factory(
            processor,
            int(rate * BLOCK_SECONDS),
            on_events=self._on_events,
            input_device=input_device or None,
            output_device=output_device or None,
            ptt_output=ptt_output,
            cos_input=cos_input,
            on_stream_dead=self._on_stream_dead,
            max_transmit_seconds=link_radio_transmit_limit(config),
            link_ptt_applied=True,
        )
        apply_saved_levels(config, self._run_mixer, sides=("link_input", "link_output"))
        try:
            engine.start()
        except Exception as error:  # PortAudio raises its own error types
            self.error = f"couldn't open the linked radio's audio devices: {error}"
            log_event(
                _logger, logging.ERROR, "audio.open_failed", self.error,
                error_code="audio.open", target="link_radio", exception=type(error).__name__, facts_in_text=False,
            )
            try:
                engine.stop()
            except Exception:
                pass
            self._release_pins()
            self._link_side = self._repeater_side = None
            self._retry_at = self._monotonic() + STREAM_RECOVER_COOLDOWN
            return
        self.engine = engine
        if self._diagnostics_store is not None:
            self._diagnostics_store.begin_engine("linked_radio", engine)
            self._diagnostics_store.begin_bridge(self._repeater_side, self._link_side)
        self.error = None
        self._attach_port(self._repeater_side)

    def _claim_pin(self, pin: int, role: str, *, output: bool, active_low: bool) -> GpioLine:
        try:
            line = self._open_pin(pin, output=output, active_low=active_low)
        except OSError as error:
            raise OSError(f"couldn't open GPIO{pin} for the linked radio's {role}: {header_pin_reason(error)}") from error
        self._pins.append(line)
        return line

    def _claim_serial(self, device: str, line: str, role: str, *, output: bool, active_low: bool) -> GpioLine:
        try:
            opened = self._open_serial(device, line, output=output, active_low=active_low)
        except OSError as error:
            raise OSError(
                f"couldn't open {device} ({line.upper()}) for the linked radio's {role}: {serial_port_reason(error)}"
            ) from error
        self._pins.append(opened)
        return opened

    def _release_pins(self) -> None:
        for line in self._pins:
            try:
                line.close()
            except OSError:
                pass
        self._pins = []

    def _stage_diagnostics(self) -> None:
        if self._diagnostics_store is None:
            return
        engine = self.engine
        if engine is not None:
            self._diagnostics_store.stage_engine_glitches("linked_radio", engine)
        if self._repeater_side is not None and self._link_side is not None:
            self._diagnostics_store.stage_bridge(self._repeater_side, self._link_side)

    def _stop(self) -> None:
        self._retry_at = None
        if self.engine is not None:
            if self._diagnostics_store is not None:
                self._diagnostics_store.end_bridge(self._repeater_side, self._link_side)
                self._diagnostics_store.end_engine("linked_radio", self.engine)
            self._attach_port(None)
            self.engine.stop()
            self.engine = None
            self._release_pins()
        self._link_side = self._repeater_side = None
        self.controller.reset()
        self._ptt_commanded = False
        self._ptt_correlation_id = None
        if self.receiving:
            # Otherwise the repeater would stay keyed for the far end.
            self._set_receiving(False)
        self.error = None
