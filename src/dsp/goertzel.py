"""Goertzel-algorithm tone detection/generation for CTCSS and DTMF.

The Goertzel algorithm is used instead of a full FFT because we only ever
need the magnitude at a small, fixed set of known frequencies (39 CTCSS
tones, 8 DTMF row/column tones) per audio block -- much cheaper than an
FFT over the whole spectrum, and it's the standard technique real repeater
controllers (and app_rpt) use for sub-audible tone squelch.

Magnitude is normalized so that a full-scale sinusoid (amplitude 1.0) sitting
exactly on a frequency bin reports a magnitude of ~1.0, regardless of block
size -- this keeps detection thresholds meaningful and stable across
different block sizes.
"""
from __future__ import annotations

import functools
import math
from dataclasses import dataclass, field
from typing import Optional

import numpy as np

from .tones import (
    DTMF_COL_FREQUENCIES_HZ,
    DTMF_FREQUENCIES_BY_DIGIT,
    DTMF_ROW_FREQUENCIES_HZ,
    CTCSS_TONES_HZ,
)


def goertzel_magnitude(block: np.ndarray, sample_rate: int, target_freq: float) -> float:
    """Return the normalized Goertzel-algorithm magnitude of target_freq within block."""
    n = len(block)
    k = int(0.5 + n * target_freq / sample_rate)
    omega = 2 * math.pi * k / n
    coeff = 2 * math.cos(omega)

    s_prev = 0.0
    s_prev2 = 0.0
    for sample in block:
        s = float(sample) + coeff * s_prev - s_prev2
        s_prev2 = s_prev
        s_prev = s

    power = s_prev2 * s_prev2 + s_prev * s_prev - coeff * s_prev * s_prev2
    return math.sqrt(max(power, 0.0)) * 2.0 / n


@functools.lru_cache(maxsize=16)
def _bin_basis(n: int, sample_rate: int, target_freqs: tuple[float, ...]) -> np.ndarray:
    ks = np.floor(0.5 + n * np.asarray(target_freqs) / sample_rate)
    return np.exp(-2j * np.pi * np.outer(ks, np.arange(n)) / n)


def _goertzel_magnitudes(block: np.ndarray, sample_rate: int, target_freqs) -> list[float]:
    """Same result as `goertzel_magnitude` per frequency -- a Goertzel filter's
    output power *is* the DFT bin's |X[k]|^2 -- but as one cached-matrix
    product instead of a Python loop per sample."""
    n = len(block)
    basis = _bin_basis(n, sample_rate, tuple(target_freqs))
    return list(np.abs(basis @ np.asarray(block, dtype=np.float64)) * 2.0 / n)


@functools.lru_cache(maxsize=16)
def _tone_basis(n: int, sample_rate: int, target_freqs: tuple[float, ...]) -> np.ndarray:
    return np.exp(-2j * np.pi * np.outer(target_freqs, np.arange(n)) / sample_rate)


def _tone_magnitudes(block: np.ndarray, sample_rate: int, target_freqs) -> list[float]:
    """Like `_goertzel_magnitudes`, but at each exact frequency instead of the
    nearest bin. A 20 ms block's bins are 50 Hz apart, and 1477 Hz falls
    halfway between two: its nearest bin reads it 3.5 dB low."""
    n = len(block)
    basis = _tone_basis(n, sample_rate, tuple(target_freqs))
    return list(np.abs(basis @ np.asarray(block, dtype=np.float64)) * 2.0 / n)


@functools.lru_cache(maxsize=16)
def _window_basis(length: int, window: int, ks: tuple[float, ...]) -> np.ndarray:
    return np.exp(-2j * np.pi * np.outer(ks, np.arange(length)) / window)


@dataclass
class CTCSSDetector:
    """Detects a locked-on CTCSS tone with hysteresis to avoid chatter.

    CTCSS tones are only 2-3 Hz apart (e.g. 165.5 vs 167.9 Hz), so a single
    short audio block doesn't give enough frequency resolution to tell them
    apart -- an FFT/Goertzel's bin resolution is sample_rate/N, and a 320
    sample (40ms @ 8kHz) block only resolves to 25 Hz bins. To get usable
    ~1 Hz resolution, this detector accumulates incoming blocks into a
    rolling `window_seconds`-long buffer, trading detection latency
    (~`window_seconds`) for accuracy.

    Re-analyzing the whole window (1 s x 50 tones) on every call is too slow
    for a Raspberry Pi 3, so the window's DFT bins are kept as running sums:
    each `feed` adds the new samples' terms and subtracts the terms of the
    samples leaving the window. Terms use each sample's position modulo the
    window length, and the bins are whole cycles per window, so the sums
    differ from a fresh DFT of the window only by a unit-magnitude phase
    per bin -- the magnitudes are the same.

    Once a tone is resolved, it must be seen for `lock_blocks` consecutive
    `decide` calls before being reported as detected, and absent for
    `unlock_blocks` consecutive calls before being reported as lost --
    mirroring how real repeater controllers debounce sub-audible tone squelch.
    """

    sample_rate: int
    tones_hz: tuple[float, ...] = CTCSS_TONES_HZ
    magnitude_threshold: float = 0.3
    lock_blocks: int = 3
    unlock_blocks: int = 3
    window_seconds: float = 1.0

    _buffer: np.ndarray = field(default_factory=lambda: np.zeros(0), init=False, repr=False)
    _position: int = field(default=0, init=False, repr=False)
    _bins: np.ndarray = field(default_factory=lambda: np.zeros(0, dtype=np.complex128), init=False, repr=False)
    _locked_tone: Optional[float] = field(default=None, init=False, repr=False)
    _candidate_tone: Optional[float] = field(default=None, init=False, repr=False)
    _candidate_count: int = field(default=0, init=False, repr=False)
    _miss_count: int = field(default=0, init=False, repr=False)

    def __post_init__(self) -> None:
        self._window = int(self.sample_rate * self.window_seconds)
        self._ks = tuple(float(k) for k in np.floor(0.5 + self._window * np.asarray(self.tones_hz) / self.sample_rate))
        self._bins = np.zeros(len(self.tones_hz), dtype=np.complex128)

    def _terms(self, samples: np.ndarray, position: int) -> np.ndarray:
        phase = np.exp(-2j * np.pi * np.asarray(self._ks) * position / self._window)
        return phase * (_window_basis(len(samples), self._window, self._ks) @ samples)

    def feed(self, block: np.ndarray) -> None:
        """Add samples to the window; cheap enough to call on every block."""
        block = np.asarray(block, dtype=np.float64).reshape(-1)
        window = self._window
        if len(block) >= window:
            self._position = (self._position + len(block) - window) % window
            self._buffer = block[-window:].copy()
            self._bins = self._terms(self._buffer, self._position)
            return
        self._bins += self._terms(block, self._position)
        overflow = len(self._buffer) + len(block) - window
        if overflow > 0:
            start = (self._position - len(self._buffer)) % window
            self._bins -= self._terms(self._buffer[:overflow], start)
        self._buffer = np.concatenate([self._buffer, block])[-window:]
        self._position = (self._position + len(block)) % window

    def process(self, block: np.ndarray) -> Optional[float]:
        self.feed(block)
        return self.decide()

    def _window_magnitudes(self) -> Optional[list[float]]:
        if len(self._buffer) < self._window:
            return None
        return list(np.abs(self._bins) * 2.0 / self._window)

    def _analysis_buffer(self) -> Optional[np.ndarray]:
        min_samples = max(self.sample_rate // 50, 1)  # one 20 ms block at 8 kHz; coarse but enough at COS open
        if len(self._buffer) < min_samples:
            return None
        return self._buffer

    def magnitude_at(self, freq_hz: float) -> Optional[float]:
        """Normalized Goertzel magnitude at an exact frequency over available audio.

        Prefer the rolling-bin magnitude when the full CTCSS window is filled and
        ``freq_hz`` matches a standard tone (same path as ``decide()``). Fall back
        to a single exact-frequency Goertzel on the short analysis buffer only when
        the window is incomplete (COS open) or the frequency is off-grid.
        """
        magnitudes = self._window_magnitudes()
        if magnitudes is not None:
            for tone_hz, magnitude in zip(self.tones_hz, magnitudes):
                if abs(tone_hz - freq_hz) < 0.05:
                    return magnitude
        block = self._analysis_buffer()
        return None if block is None else goertzel_magnitude(block, self.sample_rate, freq_hz)

    def strongest_below(self, max_hz: float = 300.0) -> tuple[Optional[float], Optional[float]]:
        """The loudest standard CTCSS tone under `max_hz`, and its magnitude.

        Uses rolling-bin magnitudes when the window is full (cheap; shared with
        ``decide()``). Short buffers at COS open still scan tones with exact
        Goertzel so Diagnostics/events have a value before the 1 s window fills.
        """
        magnitudes = self._window_magnitudes()
        if magnitudes is not None:
            best_hz: Optional[float] = None
            best_mag = -1.0
            for tone_hz, magnitude in zip(self.tones_hz, magnitudes):
                if tone_hz >= max_hz:
                    continue
                if magnitude > best_mag:
                    best_hz, best_mag = tone_hz, magnitude
            return (best_hz, best_mag) if best_hz is not None else (None, None)

        block = self._analysis_buffer()
        if block is None:
            return None, None
        best_hz = None
        best_mag = -1.0
        for tone_hz in self.tones_hz:
            if tone_hz >= max_hz:
                continue
            magnitude = goertzel_magnitude(block, self.sample_rate, tone_hz)
            if magnitude > best_mag:
                best_hz, best_mag = tone_hz, magnitude
        return (best_hz, best_mag) if best_hz is not None else (None, None)

    def decide(self) -> Optional[float]:
        if len(self._buffer) < self._window:
            return self._locked_tone  # not enough data yet to resolve tones reliably

        magnitudes = self._window_magnitudes()
        assert magnitudes is not None
        best_index = max(range(len(magnitudes)), key=lambda i: magnitudes[i])
        best_tone = self.tones_hz[best_index]
        best_magnitude = magnitudes[best_index]

        detected = best_tone if best_magnitude >= self.magnitude_threshold else None

        if detected is None:
            self._candidate_tone = None
            self._candidate_count = 0
            if self._locked_tone is not None:
                self._miss_count += 1
                if self._miss_count >= self.unlock_blocks:
                    self._locked_tone = None
                    self._miss_count = 0
            return self._locked_tone

        if detected == self._locked_tone:
            self._miss_count = 0
            return self._locked_tone

        if detected == self._candidate_tone:
            self._candidate_count += 1
        else:
            self._candidate_tone = detected
            self._candidate_count = 1

        if self._candidate_count >= self.lock_blocks:
            self._locked_tone = detected
            self._candidate_tone = None
            self._candidate_count = 0
            self._miss_count = 0

        return self._locked_tone


@dataclass
class DTMFDetector:
    """Detects DTMF digits from row/column Goertzel magnitudes.

    Requires a digit to be present for `press_blocks` consecutive blocks
    before reporting it (debounce), and requires the tone pair to drop out
    before the same digit can be reported again, so a held-down key produces
    one digit event, not a stream of repeats.

    Like `ToneBurstDetector`, a block only counts when the tone pair holds
    most of its energy (`purity`: 1.0 for a clean pair), so the absolute
    `magnitude_threshold` can stay low enough for quiet interfaces without
    voice or squelch noise passing for a digit.
    """

    sample_rate: int
    magnitude_threshold: float = 0.3
    twist_ratio_db: float = 8.0  # how much louder the column (high) tone may be
    reverse_twist_db: float = 12.0  # how much louder the row tone may be: FM handhelds roll off the high tones
    press_blocks: int = 2
    purity: float = 0.6
    release_blocks: int = 3  # a held key's tones can dip over the air; that isn't a new press

    _candidate_digit: Optional[str] = field(default=None, init=False, repr=False)
    _candidate_count: int = field(default=0, init=False, repr=False)
    _last_reported_digit: Optional[str] = field(default=None, init=False, repr=False)
    _missed_blocks: int = field(default=0, init=False, repr=False)

    @property
    def holding(self) -> Optional[str]:
        """The reported digit whose tones are still present in the last block."""
        return self._last_reported_digit

    def process(self, block: np.ndarray) -> Optional[str]:
        if np.count_nonzero(block) < 0.75 * len(block):
            return None  # a sound card filling late input with silence, not a released key
        row_magnitudes = _tone_magnitudes(block, self.sample_rate, DTMF_ROW_FREQUENCIES_HZ)
        col_magnitudes = _tone_magnitudes(block, self.sample_rate, DTMF_COL_FREQUENCIES_HZ)

        best_row = max(range(4), key=lambda i: row_magnitudes[i])
        best_col = max(range(4), key=lambda i: col_magnitudes[i])

        digit = None
        rms = float(np.sqrt(np.mean(np.square(block, dtype=np.float64)))) if len(block) else 0.0
        if (
            row_magnitudes[best_row] >= self.magnitude_threshold
            and col_magnitudes[best_col] >= self.magnitude_threshold
            and math.hypot(row_magnitudes[best_row], col_magnitudes[best_col]) >= self.purity * math.sqrt(2) * rms
        ):
            twist_db = 20 * math.log10(col_magnitudes[best_col] / row_magnitudes[best_row])
            if -self.reverse_twist_db <= twist_db <= self.twist_ratio_db:
                row_freq = DTMF_ROW_FREQUENCIES_HZ[best_row]
                col_freq = DTMF_COL_FREQUENCIES_HZ[best_col]
                for candidate, freqs in DTMF_FREQUENCIES_BY_DIGIT.items():
                    if freqs == (row_freq, col_freq):
                        digit = candidate
                        break

        if digit is not None and digit == self._last_reported_digit:
            self._missed_blocks = 0
            return None  # still holding the same key -- already reported

        if self._last_reported_digit is not None:
            self._missed_blocks += 1
            if self._missed_blocks < self.release_blocks:
                return None
            self._last_reported_digit = None
            self._missed_blocks = 0

        if digit is None:
            self._candidate_digit = None
            self._candidate_count = 0
            return None

        if digit == self._candidate_digit:
            self._candidate_count += 1
        else:
            self._candidate_digit = digit
            self._candidate_count = 1

        if self._candidate_count >= self.press_blocks:
            self._last_reported_digit = digit
            self._candidate_digit = None
            self._candidate_count = 0
            return digit

        return None


TONE_BURST_HZ = 1750.0


@dataclass
class ToneBurstDetector:
    """Detects a 1750 Hz access burst held for at least `min_seconds`.

    Voice has energy near 1750 Hz too, so a block only counts when that bin
    holds most of the block's energy (`purity`: 1.0 for a pure tone, whose
    normalized magnitude is its amplitude, sqrt(2) x its RMS). A 20 ms block
    puts 1750 Hz exactly on a bin at 8, 16, 44.1 or 48 kHz.
    """

    sample_rate: int
    min_seconds: float = 0.3
    magnitude_threshold: float = 0.02
    purity: float = 0.5

    present: bool = field(default=False, init=False)
    _held: float = field(default=0.0, init=False, repr=False)
    _reported: bool = field(default=False, init=False, repr=False)

    def process(self, block: np.ndarray) -> bool:
        """True once per burst, on the block where it reaches `min_seconds`."""
        n = len(block)
        magnitude = _goertzel_magnitudes(block, self.sample_rate, (TONE_BURST_HZ,))[0] if n else 0.0
        rms = float(np.sqrt(np.mean(np.square(block, dtype=np.float64)))) if n else 0.0
        self.present = magnitude >= self.magnitude_threshold and magnitude >= self.purity * math.sqrt(2) * rms
        if not self.present:
            self._held = 0.0
            self._reported = False
            return False
        self._held += n / self.sample_rate
        if self._reported or self._held < self.min_seconds - 1e-9:
            return False
        self._reported = True
        return True


def ctcss_tone(freq_hz: float, sample_rate: int, num_samples: int, amplitude: float = 0.1) -> np.ndarray:
    """Generate a sub-audible CTCSS tone to overlay on outgoing transmit audio."""
    t = np.arange(num_samples) / sample_rate
    return amplitude * np.sin(2 * math.pi * freq_hz * t)


def dtmf_tone(digit: str, sample_rate: int, num_samples: int, amplitude: float = 0.3) -> np.ndarray:
    """Generate a standard dual-tone DTMF burst for the given keypad digit."""
    row_freq, col_freq = DTMF_FREQUENCIES_BY_DIGIT[digit]
    t = np.arange(num_samples) / sample_rate
    return amplitude * (np.sin(2 * math.pi * row_freq * t) + np.sin(2 * math.pi * col_freq * t)) / 2
