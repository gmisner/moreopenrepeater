"""Runs an AudioProcessor against real audio devices.

Threads:
  - PortAudio's callback thread only moves blocks between queues
    (`AudioBlockPump`) -- it must never block.
  - A worker thread takes each receive block, runs `AudioProcessor.process`,
    queues the transmit block, drives the PTT output when "transmitting"
    changes, and hands controller events to `on_events` (which must be
    thread-safe -- the API layer uses `loop.call_soon_threadsafe`).
  - Optionally, a thread polling a hardware COS input (CM108 GPIO), since
    reading it can block.
"""
from __future__ import annotations

import logging
import queue
import threading
import time
from typing import Callable, Optional

import numpy as np

from controller.events import ControllerEvent

from .audio_stream import AudioStream
from .processor import AudioProcessor
from .receiver import level_db
from .resample import StreamResampler

_logger = logging.getLogger("moreopenrepeater.audio")

QUEUE_BLOCKS = 10
PRIME_BLOCKS = 2  # output cushion so the first callbacks aren't starved
COS_POLL_SECONDS = 0.02
PTT_RETRY_SECONDS = 0.05
PTT_RETRY_MAX_SECONDS = 1.0
PTT_RELEASE_DELAYS = (0, 0.05, 0.1, 0.2)
# The stream's glitch counters, each reported to `on_glitch` as it goes up.
# A block this quiet or quieter going to the transmitter is silence, not a voice.
TX_AUDIO_FLOOR_DB = -50.0

GLITCH_COUNTERS = ("dropped_input_blocks", "starved_output_blocks", "input_overflows", "output_underflows")


class AudioEngine:
    def __init__(
        self,
        processor: AudioProcessor,
        block_size: int,
        on_events: Callable[[list[ControllerEvent]], None],
        input_device: Optional[str] = None,
        output_device: Optional[str] = None,
        ptt_output: Optional[Callable[[bool], None]] = None,
        cos_input: Optional[Callable[[], bool]] = None,
        stream_factory: Callable[..., AudioStream] = AudioStream,
        on_audio: Optional[Callable[[np.ndarray, np.ndarray], None]] = None,
        on_glitch: Optional[Callable[[str, int], None]] = None,
        on_stream_dead: Optional[Callable[[], None]] = None,
        ptt_allowed: Optional[Callable[[], bool]] = None,
    ) -> None:
        """`on_audio(received, transmitted)` sees every processing block, on
        the worker thread -- it must be quick. `on_glitch(counter, count)`
        too: a GLITCH_COUNTERS name and how much it just went up.
        `on_stream_dead` runs once when the PortAudio stream goes inactive
        (USB unplug / device reset), still on the worker thread."""
        self._on_glitch = on_glitch
        self._on_stream_dead = on_stream_dead
        self._stream_dead_reported = False
        self._glitches_seen = dict.fromkeys(GLITCH_COUNTERS, 0)
        self.processor = processor
        self._on_audio = on_audio
        self.block_size = block_size
        self._on_events = on_events
        self._input_device = input_device
        self._output_device = output_device
        self._ptt_output = ptt_output
        self._ptt_allowed = ptt_allowed
        self._cos_input = cos_input
        self._stream_factory = stream_factory
        self._input: "queue.Queue[np.ndarray]" = queue.Queue(maxsize=QUEUE_BLOCKS)
        self._output: "queue.Queue[np.ndarray]" = queue.Queue(maxsize=QUEUE_BLOCKS)
        self._stream: Optional[AudioStream] = None
        self._threads: list[threading.Thread] = []
        self._stop = threading.Event()
        self._ptt_lock = threading.Lock()
        self._ptt_inhibited = False
        self._ptt_blocked = False
        self._ptt_retry_at = 0.0
        self._ptt_retry_delay = PTT_RETRY_SECONDS
        self.ptt_error: Optional[str] = None
        self.transmitting = False
        # What was handed to the output device while the transmitter was keyed (worker thread writes):
        # proof that audio, not just a carrier, went out.
        self.tx_keyed_ms = 0.0
        self.tx_audio_ms = 0.0
        self.tx_peak_db = -120.0
        self.tx_key_count = 0
        self._key: Optional[dict] = None  # the key-up in progress
        self.last_key: Optional[dict] = None  # the one before: keyed_ms, audio_ms, peak_db, ended_at (monotonic)
        self.last_block_at: Optional[float] = None  # time.monotonic(); the watchdog checks it
        self._ptt_pulse = threading.Lock()  # one wiring test at a time
        self._configure_device(processor.settings.sample_rate, block_size)

    def _configure_device(self, device_rate: int, device_block_size: int) -> None:
        rate = self.processor.settings.sample_rate
        self.device_sample_rate = device_rate
        self._device_block_size = device_block_size
        self._rx_resampler = StreamResampler(device_rate, rate)
        self._tx_resampler = StreamResampler(rate, device_rate)
        self._rx_pending = np.zeros(0, dtype=np.float32)
        self._tx_pending = np.zeros(0, dtype=np.float32)

    @property
    def running(self) -> bool:
        stream = self._stream
        return stream is not None and getattr(stream, "active", True)

    @property
    def dropped_input_blocks(self) -> int:
        return self._stream.dropped_input_blocks if self._stream else 0

    @property
    def starved_output_blocks(self) -> int:
        return self._stream.starved_output_blocks if self._stream else 0

    def glitch_counts(self) -> dict[str, int]:
        return {name: getattr(self._stream, name, 0) if self._stream else 0 for name in GLITCH_COUNTERS}

    def check_glitches(self) -> None:
        """Report counters that went up since the last check (worker thread)."""
        for name, count in self.glitch_counts().items():
            new = count - self._glitches_seen[name]
            self._glitches_seen[name] = count
            if new > 0 and self._on_glitch is not None:
                self._on_glitch(name, new)

    def start(self) -> None:
        self._stop.clear()
        self._ptt_inhibited = False
        self._stream_dead_reported = False
        rate = self.processor.settings.sample_rate
        self._stream = self._stream_factory(
            sample_rate=rate,
            block_size=self.block_size,
            input_queue=self._input,
            output_queue=self._output,
            device=(self._input_device, self._output_device),
        )
        self._configure_device(self._stream.sample_rate, self._stream.block_size)
        self._glitches_seen = dict.fromkeys(GLITCH_COUNTERS, 0)
        silence = np.zeros((self._device_block_size, 1), dtype=np.float32)
        for _ in range(PRIME_BLOCKS):
            self._output.put_nowait(silence)
        self.last_block_at = time.monotonic()
        # Start the stream before the worker so `active` is true before the
        # first `_stream_went_away` check (otherwise a fresh start looks dead).
        self._stream.start()
        self._threads = [threading.Thread(target=self._work, name="audio-worker", daemon=True)]
        if self._cos_input is not None:
            self._threads.append(threading.Thread(target=self._poll_cos, name="audio-cos", daemon=True))
        for thread in self._threads:
            thread.start()
        _logger.info(
            "audio engine started (in=%s, out=%s, device %d Hz, processing %d Hz)",
            self._input_device or "default", self._output_device or "default", self.device_sample_rate, rate,
        )

    def stop(self) -> None:
        self._stop.set()
        self.release_ptt(force=False)
        if self._stream is not None:
            try:
                self._stream.stop()
            except Exception:
                _logger.exception("couldn't close the audio stream")
            finally:
                self._stream = None
        current = threading.current_thread()
        for thread in self._threads:
            if thread is not current:
                thread.join(timeout=1.0)
        self._threads = []
        _logger.info("audio engine stopped")

    def process_one(self, block: np.ndarray) -> None:
        """One worker step for one device block -- separate from the thread
        loop for testing. Resampling can make a device block a sample more or
        less than one processing block, so both directions go through FIFOs."""
        rx = self._rx_resampler.process(block)
        self._rx_pending = np.concatenate([self._rx_pending, rx])
        while len(self._rx_pending) >= self.block_size:
            chunk = self._rx_pending[: self.block_size]
            self._rx_pending = self._rx_pending[self.block_size :]
            result = self.processor.process(chunk)
            if self._on_audio is not None:
                self._on_audio(chunk, result.out)
            self._tx_pending = np.concatenate([self._tx_pending, self._tx_resampler.process(result.out)])
            self._set_transmitting(result.transmitting)
            self._count_tx(result.out, result.transmitting)
            if result.events:
                self._on_events(result.events)
        while len(self._tx_pending) >= self._device_block_size:
            out = self._tx_pending[: self._device_block_size]
            self._tx_pending = self._tx_pending[self._device_block_size :]
            try:
                self._output.put_nowait(out.reshape(-1, 1))
            except queue.Full:
                pass  # the callback fell behind; dropping beats unbounded latency

    def _count_tx(self, out: np.ndarray, transmitting: bool) -> None:
        key = self._key
        if not transmitting:
            if key is not None:  # the key-up just ended: keep its summary for whoever asks next
                key["ended_at"] = time.monotonic()
                self.last_key, self._key = key, None
            return
        if key is None:
            self.tx_key_count += 1
            key = self._key = {"keyed_ms": 0.0, "audio_ms": 0.0, "peak_db": -120.0}
        ms = 1000.0 * len(out) / self.processor.settings.sample_rate
        level = level_db(out)
        self.tx_keyed_ms += ms
        key["keyed_ms"] += ms
        if level > TX_AUDIO_FLOOR_DB:
            self.tx_audio_ms += ms
            key["audio_ms"] += ms
        self.tx_peak_db = max(self.tx_peak_db, level)
        key["peak_db"] = max(key["peak_db"], level)

    def _work(self) -> None:
        while not self._stop.is_set():
            if self._stream_went_away():
                return
            try:
                block = self._input.get(timeout=0.2)
            except queue.Empty:
                self._retry_ptt()
                continue
            try:
                self.process_one(block)
                self.check_glitches()
            except Exception:
                _logger.exception("audio processing failed for one block")
            self.last_block_at = time.monotonic()

    def _stream_went_away(self) -> bool:
        stream = self._stream
        if stream is None or getattr(stream, "active", True):
            return False
        if self._stream_dead_reported:
            return True
        self._stream_dead_reported = True
        _logger.error("audio stream died (USB unplug or device reset)")
        callback = self._on_stream_dead
        if callback is not None:
            try:
                callback()
            except Exception:
                _logger.exception("audio stream-death handler failed")
        return True

    def _poll_cos(self) -> None:
        assert self._cos_input is not None
        while not self._stop.wait(COS_POLL_SECONDS):
            if self._stream_went_away():
                return
            try:
                self.processor.set_external_cos(self._cos_input())
            except OSError:
                _logger.exception("reading hardware COS failed")
                self._stop.wait(1.0)

    def _write_ptt(self, active: bool) -> bool:
        """Record the last successful write. Caller holds the PTT lock."""
        try:
            if self._ptt_output is not None:
                self._ptt_output(active)
        except OSError as error:
            action = "key" if active else "release"
            message = f"Couldn't {action} hardware PTT: {error}"
            if message != self.ptt_error:
                _logger.error("%s", message)
            self.ptt_error = message
            self._ptt_blocked |= active
            self._ptt_retry_at = time.monotonic() + self._ptt_retry_delay
            self._ptt_retry_delay = min(2 * self._ptt_retry_delay, PTT_RETRY_MAX_SECONDS)
            return False
        self.transmitting = active
        self.ptt_error = None
        self._ptt_retry_delay = PTT_RETRY_SECONDS
        return True

    def _retry_ptt(self) -> None:
        with self._ptt_lock:
            if self.ptt_error is not None and not self._ptt_inhibited and time.monotonic() >= self._ptt_retry_at:
                self._write_ptt(False)

    def _set_transmitting(self, active: bool) -> None:
        with self._ptt_lock:
            if self._ptt_inhibited:
                return
            if active and self._ptt_allowed is not None and not self._ptt_allowed():
                active = False
            if not active:
                self._ptt_blocked = False
            if self.ptt_error is not None:
                self._ptt_blocked |= active
                if time.monotonic() >= self._ptt_retry_at:
                    self._write_ptt(False)
            elif active != self.transmitting and not self._ptt_blocked:
                self._write_ptt(active)

    def confirm_ptt_idle(self) -> bool:
        """Confirm an idle output before starting a replacement audio stream."""
        with self._ptt_lock:
            return self._write_ptt(False)

    def pulse_ptt(self, seconds: float) -> None:
        """Key hardware PTT for `seconds` so an operator can watch the TX light.

        Blocks the caller. While the pulse runs, the processor cannot change
        PTT; when it ends (or the engine stops), PTT is released.
        """
        if seconds <= 0:
            raise ValueError("PTT test duration must be positive")
        if self._ptt_output is None:
            raise RuntimeError("PTT isn't configured on this radio")
        if not self._ptt_pulse.acquire(blocking=False):
            raise RuntimeError("A PTT test is already running")
        try:
            with self._ptt_lock:
                if self._ptt_inhibited:
                    raise RuntimeError("Audio is stopping; try again")
                self._ptt_inhibited = True
                if not self._write_ptt(True):
                    self._ptt_inhibited = False
                    raise RuntimeError(self.ptt_error or "Couldn't key hardware PTT")
            _logger.info("PTT test: keyed for %.1f s", seconds)
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline and not self._stop.is_set():
                time.sleep(min(0.05, max(0.0, deadline - time.monotonic())))
        finally:
            with self._ptt_lock:
                self._write_ptt(False)
                if not self._stop.is_set():
                    self._ptt_inhibited = False
            self._ptt_pulse.release()
            _logger.info("PTT test: released")

    def release_ptt(self, *, force: bool = True) -> None:
        """Inhibit further keying and try to release PTT before hardware closes."""
        with self._ptt_lock:
            self._ptt_inhibited = True
            if not (force or self.transmitting or self.ptt_error is not None):
                return
            for delay in PTT_RELEASE_DELAYS:
                if delay:
                    time.sleep(delay)
                if self._write_ptt(False):
                    return
            _logger.critical("hardware PTT release could not be confirmed: %s", self.ptt_error)
