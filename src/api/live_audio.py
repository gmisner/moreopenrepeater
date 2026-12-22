"""Connects the live audio engine to the repeater service.

  - Starts, stops and restarts the `AudioEngine` as the dashboard settings
    change (device or COS-source changes restart it; level/gain settings
    apply live).
  - Implements the service's `AudioOutput`: PTT, "repeat receive audio",
    and clip playback (from the renderer's cache when possible, otherwise
    rendered off the event loop first).
  - Forwards detected carrier / CTCSS / DTMF back to the service on the
    event loop thread.
  - Records repeated transmissions (when turned on), and runs parrot: once
    armed, the next transmission isn't repeated live but saved and played
    back after the user unkeys.

A CM108 USB interface, found at startup (Linux), keys the radio's PTT and
can supply COS. Its
spare pins are `api.gpio`'s. On a Raspberry Pi, PTT and COS can use header
pins instead, and anywhere a serial port's modem lines; both are held only
while the engine runs.
"""
from __future__ import annotations

import asyncio
import collections
import dataclasses
import logging
import os
import stat
from pathlib import Path
import subprocess
import threading
import time
from typing import Callable, Optional

import numpy as np

from audio_io.capture import capture_input
from audio_io.cm108 import CM108Interface, LinuxHidrawDevice, find_interfaces
from audio_io.engine import GLITCH_COUNTERS, AudioEngine
from audio_io.openings import ReceiverOpening
from audio_io.patch import LinkAudio, PatchAudio
from audio_io.pi_gpio import GpioLine, open_header_pin
from audio_io.processor import AudioProcessor, ProcessorSettings
from audio_io.serial_lines import open_serial_line
from controller.events import COSChanged, CTCSSChanged
from controller.state_machine import TRANSMITTING_ID, RepeaterConfig
from observability import log_event
from playout.renderer import RECORDING_PREFIX, ClipRenderer, UnknownClipError
from playout.tts import TTSError

from .audio_diagnostics_store import AudioDiagnosticsStore
from .audio_devices import list_audio_devices, resolve_audio_device
from .boards import run_amixer
from .host_hardware import header_pin_reason, serial_port_reason
from .mixer import apply_saved_levels
from .monitor import AudioMonitor
from .recordings import RecordingStore
from .service.core_handle import CoreHandle
from .tx_limit import repeater_transmit_limit

_logger = logging.getLogger("moreopenrepeater.audio")
_receiver_logger = logging.getLogger("moreopenrepeater.receiver")
OPENINGS_KEPT = 200
GLITCHES_KEPT = 200
GLITCH_MERGE_SECONDS = 1.0  # more of the same glitch this soon joins the last entry instead of logging again
GLITCH_LABELS = {
    "dropped_input_blocks": ("receive block", "dropped (processing fell behind)"),
    "starved_output_blocks": ("transmit block", "with no audio ready in time"),
    "input_overflows": ("sound card receive overrun", ""),
    "output_underflows": ("sound card transmit underrun", ""),
}

BLOCK_SECONDS = 0.02
MIN_RECORDING_SECONDS = 1.0  # shorter captures are kerchunks, not worth keeping
MAX_RECORDING_SECONDS = 300.0
MAX_PARROT_SECONDS = 30.0
PARROT_ARMED_SECONDS = 60.0  # give up waiting for the parrot transmission after this
STREAM_RECOVER_COOLDOWN = 5.0
STREAM_RECOVER_MAX_DELAY = 60.0
# A card that dropped off USB is usually back within a few seconds, so look for it every second for a while before
# falling back to the slower, doubling retries (STREAM_RECOVER_COOLDOWN) that suit a card that is really gone.
STREAM_REOPEN_POLL_SECONDS = 1.0
STREAM_REOPEN_QUICK_SECONDS = 20.0
# An ID cut off by the card dropping is sent again once audio is back, but at most this often. Sending it again keys
# the transmitter, and a card that drops on every keying would otherwise key it over and over for as long as it kept
# dropping.
ID_REPLAY_MIN_SECONDS = 300.0
_RESTART_FIELDS = (
    "audio_enabled",
    "audio_input_device",
    "audio_output_device",
    "cos_source",
    "cos_polarity",
    "cos_gpio_pin",
    "cos_serial_device",
    "cos_serial_line",
    "ptt_output",
    "ptt_gpio_pin",
    "ptt_serial_device",
    "ptt_serial_line",
    "ptt_polarity",
)
HARDWARE_COS = ("cm108", "gpio", "serial")
RX_LOST_MESSAGE = (
    "The receiver's USB interface can't be read, so carrier detect reads as closed and the repeater will not repeat. "
    "It is found again by itself when it is plugged back in. In Docker, restart the core after a replug: its device "
    "node is fixed when it starts."
)
RX_COS_RETRY_SECONDS = 1.0  # between tries at a split repeater's receive interface once it cannot be read
# Same names on RepeaterConfig and ProcessorSettings; applied without a restart.
_LIVE_FIELDS = (
    "vox_threshold_db", "vox_hold", "vox_dtmf_hold", "tx_gain_db", "tx_ctcss_hz", "tx_ctcss_level_db", "squelch_tail_ms", "tx_delay_ms",
    "dtmf_mute", "rx_deemphasis", "tx_preemphasis",
)


def describe_opening(opening: ReceiverOpening) -> str:
    parts = [f"{opening.duration:.1f} s", f"opened at {opening.open_db:.0f} dBFS", f"peak {opening.peak_db:.0f} dBFS"]
    if opening.strongest_hz is not None:
        parts.append(f"strongest {opening.strongest_hz:.0f} Hz ({opening.tone_share:.0%} of the audio)")
    parts.append(f"CTCSS {opening.ctcss_hz:g} Hz" if opening.ctcss_hz is not None else "no CTCSS")
    if opening.dtmf_digits:
        parts.append(f"DTMF {opening.dtmf_digits}")
    if opening.after_tx == 0.0:
        parts.append("while the repeater was transmitting")
    elif opening.after_tx is not None:
        parts.append(f"{opening.after_tx:.1f} s after the repeater unkeyed")
    return ", ".join(parts)


def _tone_burst_ms(config) -> Optional[float]:
    return config.tone_burst_ms if config.access_mode == "tone_burst" else None


def cm108_from_env(env: dict, find: Callable[[], list[dict]] = find_interfaces) -> Optional[CM108Interface]:
    """`MOREOPENREPEATER_CM108_HIDRAW`: a /dev/hidrawN path, "off", or
    "auto" (the default) for the first CM108 plugged in at startup."""
    setting = env.get("MOREOPENREPEATER_CM108_HIDRAW", "").strip() or "auto"
    if setting == "off":
        return None
    if setting != "auto":
        return _unkeyed(CM108Interface(LinuxHidrawDevice(setting), find=find))
    found = find()
    if not found:
        return None
    path = found[0]["path"]
    try:
        device = LinuxHidrawDevice(path)
    except OSError as error:
        log_event(
            _logger, logging.ERROR, "cm108.open_failed", f"found a CM108 interface at {path} but couldn't open it: {error}",
            error_code="cm108.open", purpose="ptt", device=path, exception=type(error).__name__, facts_in_text=False,
        )
        return None
    _logger.info("using the CM108 interface at %s (%s)", path, found[0]["name"])
    return _unkeyed(CM108Interface(device, find=find, stable_id=found[0].get("stable_id")))


_HIDRAW_SYSFS = Path("/sys/class/hidraw")  # where a hidraw node's major:minor is read; the tests point it at a made-up one


def _explicit_cm108_identity(path: str, find: Callable[[], list[dict]]) -> str:
    """Resolve a native symlink or a Docker device alias to exactly one USB identity."""
    device = os.stat(path)
    if not stat.S_ISCHR(device.st_mode):
        raise ValueError(f"{path} is not a character device")
    number = f"{os.major(device.st_rdev)}:{os.minor(device.st_rdev)}"
    matches = []
    for entry in find():
        try:
            sys_number = (_HIDRAW_SYSFS / Path(entry["path"]).name / "dev").read_text().strip()
        except OSError:
            continue
        if sys_number == number:
            matches.append(entry)
    if len(matches) != 1 or not matches[0].get("stable_id"):
        raise ValueError(f"cannot uniquely identify CM108/AIOC at {path}")
    identity = matches[0]["stable_id"]
    if sum(entry.get("stable_id") == identity for entry in find()) != 1:
        raise ValueError(f"ambiguous CM108/AIOC USB identity at {path}")
    return identity


def _open_explicit_cm108(path: str, identity: str, find: Callable[[], list[dict]]) -> CM108Interface:
    def checked_open(candidate: str):
        if _explicit_cm108_identity(candidate, find) != identity:
            raise OSError("CM108/AIOC identity changed; refusing to open")
        return LinuxHidrawDevice(candidate)

    def role_find():
        # Only reopen the explicitly mapped role, never another hidraw node.
        try:
            if _explicit_cm108_identity(path, find) == identity:
                return [{"path": path, "stable_id": identity}]
        except (OSError, ValueError):
            pass
        return []

    def safe_open(candidate: str):
        try:
            return checked_open(candidate)
        except ValueError as error:
            raise OSError(str(error)) from error

    return CM108Interface(safe_open(path), find=role_find, open_device=safe_open, stable_id=identity)


def primary_cm108_from_env(
    env: dict, find: Callable[[], list[dict]] = find_interfaces,
) -> tuple[Optional[CM108Interface], Optional[CM108Interface]]:
    """Return TX and optional dedicated RX. Explicit split mode never auto-selects."""
    rx_path = env.get("MOREOPENREPEATER_RX_CM108_HIDRAW", "").strip()
    if not rx_path:
        return cm108_from_env(env, find), None
    tx_path = env.get("MOREOPENREPEATER_CM108_HIDRAW", "").strip()
    if not tx_path.startswith("/") or not rx_path.startswith("/"):
        raise ValueError("split CM108 mode requires explicit RX and TX device paths")
    tx_id = _explicit_cm108_identity(tx_path, find)
    rx_id = _explicit_cm108_identity(rx_path, find)
    if tx_id == rx_id:
        raise ValueError("primary RX and TX must use different CM108/AIOC devices")
    link_path = env.get("MOREOPENREPEATER_LINK_CM108_HIDRAW", "off").strip()
    if link_path not in ("", "off"):
        if not link_path.startswith("/"):
            raise ValueError("split CM108 mode requires an explicit link device or off")
        if _explicit_cm108_identity(link_path, find) in (rx_id, tx_id):
            raise ValueError("link CM108 cannot share either primary repeater interface")

    tx = _open_explicit_cm108(tx_path, tx_id, find)
    try:
        tx.set_ptt(False)
        rx = _open_explicit_cm108(rx_path, rx_id, find)
        try:
            rx.set_ptt(False)
        except Exception:
            rx.device.close()
            raise
    except Exception:
        tx.device.close()
        raise
    return tx, rx


def link_cm108_from_env(
    env: dict, repeater: Optional[CM108Interface], find: Callable[[], list[dict]] = find_interfaces
) -> Optional[CM108Interface]:
    """The link radio's CM108 (api.link_radio). `MOREOPENREPEATER_LINK_CM108_HIDRAW`:
    a /dev/hidrawN path, "off", or "auto" (the default) for the first one
    plugged in that the repeater isn't using."""
    default = "off" if env.get("MOREOPENREPEATER_RX_CM108_HIDRAW", "").strip() else "auto"
    setting = env.get("MOREOPENREPEATER_LINK_CM108_HIDRAW", "").strip() or default
    if setting == "off":
        return None
    if env.get("MOREOPENREPEATER_RX_CM108_HIDRAW", "").strip():
        # Revalidate all three identities each time the link is opened.
        tx_path = env.get("MOREOPENREPEATER_CM108_HIDRAW", "").strip()
        rx_path = env["MOREOPENREPEATER_RX_CM108_HIDRAW"].strip()
        if not setting.startswith("/"):
            raise ValueError("split CM108 mode requires an explicit link device or off")
        identity = _explicit_cm108_identity(setting, find)
        if identity in (_explicit_cm108_identity(tx_path, find), _explicit_cm108_identity(rx_path, find)):
            raise ValueError("link CM108 cannot share either primary repeater interface")
        interface = _open_explicit_cm108(setting, identity, find)
        try:
            interface.set_ptt(False)
        except Exception:
            interface.device.close()
            raise
        return interface
    if setting == "auto":
        taken = getattr(repeater.device, "path", None) if repeater is not None else None
        spare = [found for found in find() if found["path"] != taken]
        if not spare:
            return None
        setting = spare[0]["path"]
    try:
        device = LinuxHidrawDevice(setting)
    except OSError as error:
        log_event(
            _logger, logging.ERROR, "cm108.open_failed", f"couldn't open the linked radio's CM108 at {setting}: {error}",
            error_code="cm108.open", purpose="linked_radio", device=setting, exception=type(error).__name__, facts_in_text=False,
        )
        return None
    matched = next((entry for entry in find() if entry["path"] == setting), None)
    _logger.info("using the CM108 interface at %s for the linked radio", setting)
    return _unkeyed(CM108Interface(device, find=find, stable_id=(matched or {}).get("stable_id")))


def _unkeyed(interface: CM108Interface) -> CM108Interface:
    """A CM108 keeps its outputs when the process holding it dies, so a
    crash or watchdog restart mid-transmission can leave the radio keyed."""
    try:
        interface.set_ptt(False)
    except OSError as error:
        log_event(
            _logger, logging.ERROR, "cm108.unkey_failed", f"couldn't unkey the CM108's PTT: {error}",
            error_code="cm108.unkey", exception=type(error).__name__, facts_in_text=False,
        )
    return interface


class LiveAudio:
    def __init__(
        self,
        service: CoreHandle,
        renderer: ClipRenderer,
        cm108: Optional[CM108Interface] = None,
        engine_factory: Callable[..., AudioEngine] = AudioEngine,
        recordings: Optional[RecordingStore] = None,
        clock: Callable[[], float] = time.time,
        monotonic: Callable[[], float] = time.monotonic,
        open_pin: Callable[..., GpioLine] = open_header_pin,
        open_serial: Callable[..., GpioLine] = open_serial_line,
        run_mixer: Callable[[list[str]], subprocess.CompletedProcess] = run_amixer,
        capture_input: Callable[..., tuple[np.ndarray, int]] = capture_input,
        diagnostics_store: Optional[AudioDiagnosticsStore] = None,
        *,
        rx_cm108: Optional[CM108Interface] = None,
    ) -> None:
        self._service = service
        self._run_mixer = run_mixer
        self._capture_input = capture_input
        self._sampling = False
        self._renderer = renderer
        # The legacy interface remains the TX/auxiliary owner. An explicitly
        # injected RX interface supplies COS only; shared hardware is the default.
        self._cm108 = cm108
        self._rx_cm108 = rx_cm108 if rx_cm108 is not None else cm108
        self._rx_cos_lost = False  # split mode: the dedicated RX interface could not be read (see _read_rx_cos)
        self._rx_cos_retry_at = 0.0
        self._engine_factory = engine_factory
        self._open_pin = open_pin
        self._open_serial = open_serial
        self._pins: list[GpioLine] = []
        self._recordings = recordings
        self._clock = clock
        self._monotonic = monotonic
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._applied: Optional[RepeaterConfig] = None
        self.engine: Optional[AudioEngine] = None
        self.error: Optional[str] = None
        self._parrot_armed_at: Optional[float] = None
        self._parrot_recording = False
        # The next transmission recorded instead of repeated, for someone else (api.mailbox).
        self._capture_armed: Optional[tuple[float, float, Callable[[np.ndarray, float], None]]] = None
        self._capture_callback: Optional[Callable[[np.ndarray, float], None]] = None
        self._capture_started_at: Optional[float] = None
        self._patch: Optional[PatchAudio] = None
        self._link: Optional[LinkAudio] = None
        self._port: Optional[LinkAudio] = None
        self._dmr: Optional[LinkAudio] = None
        self._arc: Optional[LinkAudio] = None
        self._arc_allstar: Optional[LinkAudio] = None
        self._arc_dmr_gw: Optional[LinkAudio] = None
        self._arc_echolink: Optional[LinkAudio] = None
        self._stopped_ptt_error: Optional[str] = None
        self._watchdog_unkeyed = threading.Event()
        self.monitor = AudioMonitor()
        # Each time the receiver opened, newest last (describe_opening).
        self.openings: collections.deque[dict] = collections.deque(maxlen=OPENINGS_KEPT)
        # Audio glitches with what the repeater was doing, newest last.
        self.glitches: collections.deque[dict] = collections.deque(maxlen=GLITCHES_KEPT)
        self._last_stream_recover = float("-inf")
        self._diagnostics_store = diagnostics_store
        self._stream_restarts = 0  # times the audio was reopened this session; persisted totals include earlier runs
        self._retry_delay = STREAM_RECOVER_COOLDOWN
        self._retry_at: Optional[float] = None
        self._retry_handle: Optional[asyncio.TimerHandle] = None
        self._retry_started_at: Optional[float] = None  # when this run of reopen attempts began
        self._lost_at: Optional[float] = None  # when a running engine's sound card was lost; None once audio is back
        self._id_interrupted = False  # a station ID was on the air when the card was lost
        self._last_id_replay = float("-inf")
        self._generation = 0
        self._closed = False

    @property
    def cm108(self) -> Optional[CM108Interface]:
        return self._cm108

    @property
    def rx_cm108(self) -> Optional[CM108Interface]:
        """The dedicated RX interface in split mode; None when RX and TX share one interface."""
        return self._rx_cm108 if self.split_cm108 else None

    @property
    def hardware_ptt(self) -> Optional[str]:
        """What keys the transmitter: "cm108", "gpio", "serial", or None (nothing)."""
        if self._service.config.ptt_output in ("gpio", "serial"):
            return self._service.config.ptt_output
        return "cm108" if self._cm108 is not None else None

    def attach(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop
        if self._diagnostics_store is not None:
            self._diagnostics_store.attach_loop(loop)
        self._service.audio_output = self
        self._service.add_config_listener(self.apply_config)
        self.apply_config(self._service.config)

    def shutdown(self) -> None:
        self._closed = True
        self._cancel_recovery()
        self._stop_engine()
        if self._diagnostics_store is not None:
            self._diagnostics_store.flush()

    def progress(self) -> Optional[float]:
        """When the engine last handled a block (time.monotonic()), or None while it isn't running."""
        engine = self.engine
        return engine.last_block_at if engine is not None and engine.running else None

    def lost_since(self) -> Optional[float]:
        """When the sound card was lost under a running engine (time.monotonic()) and has not come back, else
        None. A container restarts the core if this goes on too long, because a restart gives it fresh device
        nodes when the card came back under a different number."""
        return self._lost_at

    def release_ptt(self) -> None:
        """Unkey the transmitter directly, from any thread, without the
        engine: for when the service is about to be killed."""
        self._watchdog_unkeyed.set()
        engine = self.engine
        if engine is not None:
            engine.release_ptt()

    def test_ptt(self, seconds: float = 2.0) -> None:
        """Key the local radio's hardware PTT for a short wiring check."""
        if not self._service.config.audio_enabled:
            raise RuntimeError("Turn on live audio first")
        engine = self.engine
        if engine is None or not engine.running:
            raise RuntimeError(self.error or "Live audio isn't running")
        engine.pulse_ptt(seconds)

    def apply_config(self, config: RepeaterConfig) -> None:
        if self._closed:
            return
        previous = self._applied
        self._applied = config
        needs_restart = previous is None or any(getattr(previous, f) != getattr(config, f) for f in _RESTART_FIELDS)
        if needs_restart:
            was_recovering = self._retry_handle is not None
            self._cancel_recovery()
            self._stop_engine()
            if config.audio_enabled:
                if was_recovering:
                    self._retry_engine(self._generation)
                else:
                    self._start_engine(config)
        elif self.engine is not None:
            settings = self.engine.processor.settings
            for field in _LIVE_FIELDS:
                setattr(settings, field, getattr(config, field))
            settings.local_repeat = config.node_mode == "repeater"
            settings.tone_burst_ms = _tone_burst_ms(config)
            self.engine.set_max_transmit_seconds(repeater_transmit_limit(config))

    @property
    def split_cm108(self) -> bool:
        """True when the primary repeater has separate RX (COS) and TX (PTT) interfaces (#613)."""
        return self._rx_cm108 is not None and self._rx_cm108 is not self._cm108

    def status(self) -> dict:
        config = self._service.config
        engine = self.engine
        # In split mode the saved audio names do not pick the devices, so report what the engine opened.
        in_use = engine is not None and self.split_cm108
        processor = engine.processor if engine else None
        retry_at, lost_at = self._retry_at, self._lost_at
        return {
            "enabled": config.audio_enabled,
            "running": engine is not None and engine.running,
            "error": self.error,
            "ptt_error": (engine.ptt_error if engine else None) or self._stopped_ptt_error,
            "retry_in_seconds": max(0.0, retry_at - self._monotonic()) if retry_at is not None else None,
            "lost_for_seconds": self._monotonic() - lost_at if lost_at is not None else None,
            "input_device": (engine._input_device if in_use else None) or config.audio_input_device,
            "output_device": (engine._output_device if in_use else None) or config.audio_output_device,
            "sample_rate": self._renderer.sample_rate,
            "device_sample_rate": engine.device_sample_rate if engine else None,
            "rx_level_db": processor.rx_level_db if processor else -120.0,
            "cos_open": processor.cos_open if processor else False,
            "ctcss_hz": processor.ctcss_hz if processor else None,
            "transmitting": engine.transmitting if engine else False,
            **self._glitch_counts(engine),
            "stream_restarts": self._stream_restart_total(),
            "hardware_ptt": self.hardware_ptt,
            "split_cm108": self.split_cm108,
            "rx_cm108_error": RX_LOST_MESSAGE if self.split_cm108 and self._rx_cos_lost else None,
            "rx_cm108_path": getattr(getattr(self._rx_cm108, "device", None), "path", None),
            "tx_cm108_path": getattr(getattr(self._cm108, "device", None), "path", None),
            "listeners": self.monitor.listener_count,
        }

    # -- AudioOutput --------------------------------------------------------

    def set_ptt(self, active: bool) -> None:
        if self.engine is not None:
            self.engine.processor.set_ptt(active)

    def set_repeating(self, repeating: bool) -> None:
        engine = self.engine
        if engine is None:
            return
        processor = engine.processor
        now = self._clock()
        if repeating:
            armed_at = self._parrot_armed_at
            # Keep the arm until a long-enough capture succeeds: a kerchunk or
            # post-prompt TX echo must not burn the one-shot parrot.
            self._parrot_recording = armed_at is not None and now - armed_at < PARROT_ARMED_SECONDS
            if armed_at is not None and not self._parrot_recording:
                self._parrot_armed_at = None
            capture, self._capture_armed = self._capture_armed, None
            if self._parrot_recording:
                processor.start_capture(MAX_PARROT_SECONDS)
                self._capture_started_at = now
            elif capture is not None and now - capture[0] < PARROT_ARMED_SECONDS:
                processor.start_capture(capture[1])
                self._capture_callback = capture[2]
                self._capture_started_at = now
            else:
                processor.set_repeating(True)
                if self._recording_wanted():
                    processor.start_capture(MAX_RECORDING_SECONDS)
                    self._capture_started_at = now
            return
        processor.set_repeating(False)
        if self._capture_started_at is None:
            return
        started_at, self._capture_started_at = self._capture_started_at, None
        parrot, self._parrot_recording = self._parrot_recording, False
        callback, self._capture_callback = self._capture_callback, None
        samples = processor.stop_capture()
        if len(samples) < MIN_RECORDING_SECONDS * self._renderer.sample_rate:
            return
        if parrot:
            self._parrot_armed_at = None
        if self._loop is None:
            return
        if callback is not None:
            self._loop.run_in_executor(None, callback, samples, started_at)
        else:
            self._loop.run_in_executor(None, self._save_recording, samples, started_at, parrot)

    def set_patch(self, patch: Optional[PatchAudio]) -> None:
        self._patch = patch
        if self.engine is not None:
            self.engine.processor.set_patch(patch)

    def set_link(self, link: Optional[LinkAudio]) -> None:
        self._link = link
        if self.engine is not None:
            self.engine.processor.set_link(link)

    def set_port(self, port: Optional[LinkAudio]) -> None:
        self._port = port
        if self.engine is not None:
            self.engine.processor.set_port(port)

    def set_dmr(self, dmr: Optional[LinkAudio]) -> None:
        self._dmr = dmr
        if self.engine is not None:
            self.engine.processor.set_dmr(dmr)

    def set_arc(self, arc: Optional[LinkAudio]) -> None:
        self._arc = arc
        if self.engine is not None:
            self.engine.processor.set_arc(arc)

    def set_arc_allstar(self, link: Optional[LinkAudio]) -> None:
        self._arc_allstar = link
        if self.engine is not None:
            self.engine.processor.set_arc_allstar(link)

    def set_arc_dmr_gw(self, link: Optional[LinkAudio]) -> None:
        self._arc_dmr_gw = link
        if self.engine is not None:
            self.engine.processor.set_arc_dmr_gw(link)

    def set_arc_echolink(self, link: Optional[LinkAudio]) -> None:
        self._arc_echolink = link
        if self.engine is not None:
            self.engine.processor.set_arc_echolink(link)

    @property
    def repeating_voice(self) -> bool:
        engine = self.engine
        return engine is not None and engine.processor.repeating_voice

    def arm_parrot(self) -> bool:
        if self.engine is None or self._recordings is None or not self._recordings.enabled:
            _logger.warning("parrot needs live audio and a recordings directory")
            return False
        self._parrot_armed_at = self._clock()
        return True

    def arm_capture(self, max_seconds: float, on_done: Callable[[np.ndarray, float], None]) -> bool:
        """Records the next transmission (instead of repeating it) and hands
        it to `on_done(samples, started_at)` on a worker thread."""
        if self.engine is None:
            return False
        self._capture_armed = (self._clock(), max_seconds, on_done)
        return True

    async def record_rx(self, seconds: float) -> tuple[np.ndarray, int]:
        """Capture `seconds` of receive audio from the live engine (no COS wait).

        Used by the commissioning score loop. Avoid running while parrot or
        transmission recording is mid-capture.
        """
        engine = self.engine
        if engine is None or not engine.running:
            raise RuntimeError("Live audio isn't running")
        processor = engine.processor
        if getattr(processor, "_capture", None) is not None:
            raise RuntimeError("Another capture is already in progress")
        rate = processor.settings.sample_rate
        processor.start_capture(seconds)
        try:
            await asyncio.sleep(seconds + 0.05)
            samples = processor.stop_capture()
        except BaseException:
            processor.stop_capture()
            raise
        return samples, rate

    async def sample_raw_rx(self, seconds: float) -> tuple[np.ndarray, int]:
        """Release the engine, record `seconds` straight from the input card, then reopen the engine.

        The raw check behind the troubleshooter (#440): it hears what `arecord` would, before VOX, CTCSS or
        the processor. The repeater is off the air while it runs, so it refuses while transmitting.
        """
        config = self._applied
        if not self._service.config.audio_enabled or config is None:
            raise RuntimeError("Turn on live audio first")
        engine = self.engine
        if engine is None or not engine.running:
            raise RuntimeError(self.error or "Live audio isn't running")
        if self._sampling:
            raise RuntimeError("A receive sample is already running")
        if engine.transmitting or self._service.ptt_active:
            raise RuntimeError("The repeater is transmitting; try again when it's idle")
        self._sampling = True
        try:
            engine.release_ptt()
            self._stop_engine()
            device, _ = self._resolve_primary_audio(config)
            future = asyncio.get_running_loop().run_in_executor(
                None, self._capture_input, device, seconds, self._renderer.sample_rate
            )
            try:
                return await asyncio.shield(future)
            except Exception as error:  # PortAudio raises its own error types
                raise RuntimeError(f"couldn't record from the input: {error}") from error
            finally:
                if not future.done():
                    await asyncio.wait({future})  # the card must be free before the engine reopens
        finally:
            self._sampling = False
            if not self._closed and self.engine is None and self._applied is not None and self._applied.audio_enabled:
                self._start_engine(self._applied)

    def play(self, clip: str) -> None:
        engine = self.engine
        if engine is None:
            return
        config = self._service.config
        samples = self._renderer.cached_samples(clip, config)
        if samples is not None:
            engine.processor.play(samples)
        elif self._loop is not None:
            self._loop.run_in_executor(None, self._render_and_play, engine, clip, config)

    # -- internals ----------------------------------------------------------

    def _recording_wanted(self) -> bool:
        return (
            self._service.config.record_transmissions
            and self._recordings is not None
            and self._recordings.enabled
        )

    def _save_recording(self, samples: np.ndarray, started_at: float, parrot: bool) -> None:
        try:
            info = self._recordings.save(samples, started_at)
            self._recordings.prune_days(self._service.config.recording_retention_days)
        except OSError:
            _logger.exception("couldn't save recording")
            return
        if parrot and info is not None and self._loop is not None:
            self._loop.call_soon_threadsafe(self._service.speak, RECORDING_PREFIX + info.id)

    def _render_and_play(self, engine: AudioEngine, clip: str, config: RepeaterConfig) -> None:
        try:
            engine.processor.play(self._renderer.render(clip, config))
        except (UnknownClipError, TTSError):
            _logger.exception("couldn't render %s for transmission", clip)

    def _on_events(self, generation: int, events) -> None:
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._forward_events, generation, events)

    def _forward_events(self, generation: int, events) -> None:
        if generation == self._generation and self.engine is not None:
            self._service.handle_audio_events(events)

    def _on_opening(self, opening: ReceiverOpening) -> None:
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._record_opening, opening)

    def _on_glitch(self, counter: str, count: int) -> None:
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._record_glitch, counter, count)

    def _glitch_counts(self, engine: Optional[AudioEngine]) -> dict[str, int]:
        if self._diagnostics_store is not None:
            return self._diagnostics_store.glitch_counts("repeater", engine)
        return engine.glitch_counts() if engine else dict.fromkeys(GLITCH_COUNTERS, 0)

    def _stream_restart_total(self) -> int:
        if self._diagnostics_store is not None:
            return self._diagnostics_store.stream_restarts("repeater")
        return self._stream_restarts

    def _record_glitch(self, counter: str, count: int) -> None:
        if self._diagnostics_store is not None and self.engine is not None:
            self._diagnostics_store.stage_engine_glitches("repeater", self.engine)
        now = self._clock()
        state, transmitting = self._service.controller.state, self._service.ptt_active
        last = self.glitches[-1] if self.glitches else None
        if (
            last is not None and last["counter"] == counter and last["state"] == state
            and last["transmitting"] == transmitting and now - last["last_at"] < GLITCH_MERGE_SECONDS
        ):
            last["count"] += count
            last["last_at"] = now
            return
        self.glitches.append(
            {"at": now, "last_at": now, "counter": counter, "count": count, "state": state, "transmitting": transmitting}
        )
        what, why = GLITCH_LABELS[counter]
        described = f"{count} {what}{'s' if count > 1 else ''}{' ' + why if why else ''}"
        log_event(
            _logger, logging.INFO, "audio.glitch",
            f"audio glitch: {described}, {'while transmitting' if transmitting else 'not transmitting'} (state {state})",
            counter=counter, count=count, state=state, transmitting=transmitting, facts_in_text=False,
        )

    def _record_opening(self, opening: ReceiverOpening) -> None:
        entry = {**dataclasses.asdict(opening), "started_at": self._clock() - opening.duration}
        self.openings.append(entry)
        log_event(
            _receiver_logger, logging.INFO, "receiver.opened", f"receiver opened: {describe_opening(opening)}",
            duration_s=round(opening.duration, 2), open_dbfs=round(opening.open_db, 1), peak_dbfs=round(opening.peak_db, 1),
            ctcss_hz=opening.ctcss_hz, after_tx_s=opening.after_tx, facts_in_text=False,
        )

    def _on_stream_dead(self, generation: int) -> None:
        """PortAudio stream went inactive (USB audio drop). Restart on the loop thread."""
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._recover_engine, generation)

    def _cancel_recovery(self) -> None:
        if self._retry_handle is not None:
            self._retry_handle.cancel()
        self._retry_handle = None
        self._retry_at = None
        self._retry_started_at = None
        self._lost_at = None
        self._id_interrupted = False
        self._last_stream_recover = float("-inf")
        self._retry_delay = STREAM_RECOVER_COOLDOWN

    def _recover_engine(self, generation: Optional[int] = None) -> None:
        if self._closed or self.engine is None or (generation is not None and generation != self._generation):
            return
        now = self._monotonic()
        self._lost_at = now  # cleared when audio is back, so a drop always starts a new one
        self._retry_started_at = now
        if self._service.controller.state == TRANSMITTING_ID:
            self._id_interrupted = True  # it did not get out; owed again once audio is back
        self._stop_engine()
        self.error = "audio stream died (USB unplug or device reset)"
        elapsed = now - self._last_stream_recover
        if elapsed >= STREAM_RECOVER_MAX_DELAY:
            self._retry_delay = STREAM_RECOVER_COOLDOWN
        if elapsed < self._retry_delay:
            self._schedule_recovery(self._retry_delay - elapsed)
        else:
            self._retry_engine(self._generation)

    def _schedule_recovery(self, delay: float, *, back_off: bool = True) -> None:
        if self._loop is None:
            return
        self._retry_at = self._monotonic() + delay
        self._retry_handle = self._loop.call_later(delay, self._retry_engine, self._generation)
        if back_off:
            self._retry_delay = min(self._retry_delay * 2, STREAM_RECOVER_MAX_DELAY)

    def _schedule_reopen(self) -> None:
        """The card is not there yet: look again in a second for the first stretch, then back off."""
        started = self._retry_started_at
        quick = started is not None and self._monotonic() - started < STREAM_REOPEN_QUICK_SECONDS
        if quick:
            self._schedule_recovery(STREAM_REOPEN_POLL_SECONDS, back_off=False)
        else:
            self._schedule_recovery(self._retry_delay)

    def _retry_engine(self, generation: int) -> None:
        config = self._applied
        if self._closed or generation != self._generation or config is None or not config.audio_enabled:
            return
        self._retry_handle = None
        self._retry_at = None
        self._last_stream_recover = self._monotonic()
        if self._diagnostics_store is not None:
            self._diagnostics_store.note_stream_restart("repeater")
        else:
            self._stream_restarts += 1
        log_event(_logger, logging.INFO, "audio.restarting", "restarting live audio after the stream died", target="live", facts_in_text=False)
        self._start_engine(config, recovering=True)
        if self.engine is None:
            self._schedule_reopen()

    def _start_engine(self, config: RepeaterConfig, *, recovering: bool = False) -> None:
        try:
            self._open_engine(config, recovering=recovering)
        except Exception as error:  # PortAudio raises its own error types
            self.error = f"couldn't open audio devices: {error}"
            log_event(
                _logger, logging.ERROR, "audio.open_failed", self.error,
                error_code="audio.open", target="live", recovering=recovering, exception=type(error).__name__, facts_in_text=False,
            )
            self._release_pins()
            if not recovering and self._retry_handle is None:
                # The card may simply not be there yet (a core restarted a moment after a USB drop): keep looking
                # instead of leaving audio dead until someone restarts the service.
                self._retry_started_at = self._monotonic()
                self._schedule_reopen()

    def _read_rx_cos(self) -> bool:
        """COS from the dedicated RX interface (split mode). A receiver that cannot be read counts as no carrier.

        The TX radio is keyed by a different device, so a dead RX interface must not leave the last carrier it saw open:
        that would hold the transmitter up until the timeout. While it is lost it is tried again once a second (as the
        engine does after any COS read error), and reading it reopens it by USB identity, so it comes back by itself when
        it is plugged in again. The loss is logged once, and the health monitor raises the alert."""
        if self._rx_cos_lost and self._monotonic() < self._rx_cos_retry_at:
            return False
        try:
            active = self._rx_cm108.read_cos()
        except OSError as error:
            self._rx_cos_retry_at = self._monotonic() + RX_COS_RETRY_SECONDS
            if not self._rx_cos_lost:
                self._rx_cos_lost = True
                log_event(
                    _logger, logging.ERROR, "cos.rx_interface_lost",
                    f"the primary receiver's CM108/AIOC can't be read; treating COS as closed: {error}",
                    error_code="cos.hardware", target="engine", facts_in_text=False,
                )
            return False
        if self._rx_cos_lost:
            self._rx_cos_lost = False
            log_event(
                _logger, logging.INFO, "cos.rx_interface_restored", "the primary receiver's CM108/AIOC is being read again",
                target="engine", facts_in_text=False,
            )
        return active

    def _resolve_primary_audio(self, config: RepeaterConfig) -> tuple[Optional[str], Optional[str]]:
        rx_id = getattr(self._rx_cm108, "_preferred_id", None)
        tx_id = getattr(self._cm108, "_preferred_id", None)
        if self.split_cm108 and rx_id and tx_id:
            devices = list_audio_devices()

            def role_audio(identity: str, channels: str) -> str:
                matches = [d["name"] for d in devices if d.get("stable_id") == identity and d.get(channels, 0) > 0]
                if len(matches) != 1:
                    raise ValueError(f"split AIOC: expected one {channels} audio device for {identity}")
                return matches[0]

            return role_audio(rx_id, "inputs"), role_audio(tx_id, "outputs")
        return resolve_audio_device(config.audio_input_device or None), resolve_audio_device(config.audio_output_device or None)

    def _open_engine(self, config: RepeaterConfig, *, recovering: bool) -> None:
        cos_source = config.cos_source
        if config.ptt_output == "cm108" and self.split_cm108 and self._cm108 is None:
            self.error = "Split CM108 TX interface is unavailable"
            return
        if cos_source == "cm108" and self._rx_cm108 is None:
            self.error = "COS source is CM108, but no CM108 interface was found when the service started"
            return
        ptt_kind = config.ptt_output
        if ptt_kind == "gpio" and cos_source == "gpio" and config.ptt_gpio_pin == config.cos_gpio_pin:
            self.error = f"PTT and COS can't both use GPIO{config.ptt_gpio_pin}"
            return
        if ptt_kind == "serial" and not config.ptt_serial_device:
            self.error = "PTT is set to a serial port, but no serial port is chosen"
            return
        if cos_source == "serial" and not config.cos_serial_device:
            self.error = "COS is set to a serial port, but no serial port is chosen"
            return
        ptt_output = self._cm108.set_ptt if self._cm108 and ptt_kind == "cm108" else None
        cos_input = (self._read_rx_cos if self.split_cm108 else self._rx_cm108.read_cos) if self._rx_cm108 and cos_source == "cm108" else None
        if self._rx_cm108 is not None:
            self._rx_cm108.cos_active_low = config.cos_polarity == "low"
        ptt_low, cos_low = config.ptt_polarity == "low", config.cos_polarity == "low"
        try:
            if ptt_kind == "gpio":
                ptt_output = self._claim_pin(config.ptt_gpio_pin, "PTT", output=True, active_low=ptt_low).write
            elif ptt_kind == "serial":
                ptt_output = self._claim_serial(
                    config.ptt_serial_device, config.ptt_serial_line, "PTT", output=True, active_low=ptt_low
                ).write
            if cos_source == "gpio":
                cos_input = self._claim_pin(config.cos_gpio_pin, "COS", output=False, active_low=cos_low).read
            elif cos_source == "serial":
                cos_input = self._claim_serial(
                    config.cos_serial_device, config.cos_serial_line, "COS", output=False, active_low=cos_low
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
                cos_source="external" if cos_source in HARDWARE_COS else cos_source,
                local_repeat=config.node_mode == "repeater",
                tone_burst_ms=_tone_burst_ms(config),
                **{field: getattr(config, field) for field in _LIVE_FIELDS},
            )
        )
        if not recovering:
            processor.set_ptt(self._service.ptt_active)
            processor.set_repeating(self._service.repeating)
        processor.set_patch(self._patch)
        processor.set_link(self._link)
        processor.set_port(self._port)
        processor.set_dmr(self._dmr)
        processor.set_arc(self._arc)
        processor.set_arc_allstar(self._arc_allstar)
        processor.set_arc_dmr_gw(self._arc_dmr_gw)
        processor.set_arc_echolink(self._arc_echolink)
        processor.on_opening = self._on_opening
        input_device, output_device = self._resolve_primary_audio(config)
        self._generation += 1
        generation = self._generation
        engine = self._engine_factory(
            processor,
            int(rate * BLOCK_SECONDS),
            on_events=lambda events: self._on_events(generation, events),
            input_device=input_device or None,
            output_device=output_device or None,
            ptt_output=ptt_output,
            cos_input=cos_input,
            on_audio=self.monitor.feed,
            on_glitch=self._on_glitch,
            on_stream_dead=lambda: self._on_stream_dead(generation),
            ptt_allowed=lambda: not self._watchdog_unkeyed.is_set(),
            max_transmit_seconds=repeater_transmit_limit(config),
        )
        if ptt_output is not None and (recovering or self._stopped_ptt_error is not None):
            if not engine.confirm_ptt_idle():
                self._stopped_ptt_error = engine.ptt_error
                raise RuntimeError(engine.ptt_error)
            self._stopped_ptt_error = None
        mixer_config = dataclasses.replace(config, audio_input_device=input_device or "", audio_output_device=output_device or "")
        apply_saved_levels(mixer_config, self._run_mixer, sides=("input", "output"))
        try:
            engine.start()
        except Exception:
            engine.stop()
            raise
        self.engine = engine
        if self._diagnostics_store is not None:
            self._diagnostics_store.begin_engine("repeater", engine)
        self.error = None
        self._lost_at = None
        self._retry_started_at = None
        if self._id_interrupted:
            self._id_interrupted = False
            now = self._monotonic()
            if now - self._last_id_replay >= ID_REPLAY_MIN_SECONDS:
                self._last_id_replay = now
                self._service.controller.id_not_heard()
                log_event(
                    _logger, logging.INFO, "station_id.replayed", "audio is back; the station ID that was cut off will go out again",
                    facts_in_text=False,
                )
            else:
                _logger.warning("audio is back; the station ID was cut off again, so it is not repeated until its next turn")

    def _claim_pin(self, pin: int, role: str, *, output: bool, active_low: bool) -> GpioLine:
        try:
            line = self._open_pin(pin, output=output, active_low=active_low)
        except OSError as error:
            raise OSError(f"couldn't open GPIO{pin} for {role}: {header_pin_reason(error)}") from error
        self._pins.append(line)
        return line

    def _claim_serial(self, device: str, line: str, role: str, *, output: bool, active_low: bool) -> GpioLine:
        try:
            opened = self._open_serial(device, line, output=output, active_low=active_low)
        except OSError as error:
            raise OSError(f"couldn't open {device} ({line.upper()}) for {role}: {serial_port_reason(error)}") from error
        self._pins.append(opened)
        return opened

    def _release_pins(self) -> None:
        for line in self._pins:
            try:
                line.close()
            except OSError:
                pass
        self._pins = []

    def _stop_engine(self) -> None:
        self._generation += 1
        engine = self.engine
        if engine is not None:
            if self._diagnostics_store is not None:
                self._diagnostics_store.end_engine("repeater", engine)
            engine.stop()
            self._stopped_ptt_error = engine.ptt_error or self._stopped_ptt_error
            self.engine = None
            self._release_pins()
            # Queued events from this engine are stale now. Clear what the controller last received.
            released = []
            if self._service.cos_active:
                released.append(COSChanged(active=False))
            if self._service.ctcss_hz is not None:
                released.append(CTCSSChanged(tone_hz=None))
            if released:
                self._service.handle_audio_events(released)
        self._capture_started_at = None
        self._parrot_recording = False
        self._capture_armed = None
        self._capture_callback = None
        self.error = None
