"""A short, bounded history of the linked radio's key-ups, for telling whether voice reached its transmitter.

The link radio adds its own CTCSS tone to everything it sends, so "the transmitter put out audio" proves nothing:
a key-up with no voice at all still carries the tone. This counts only the voice the repeater side offered to the
link (`LinkRadio.pump`), so each key-up says how long the transmitter was keyed, how much voice went into it, and
how loud that voice was.

Everything here is a few integer additions per 20 ms block, in memory, with a fixed size. It never touches a
device, the transmitter or the disk.
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass
from typing import Optional

KEYUPS_KEPT = 50
BLOCK_MS = 20
# A block quieter than this is silence, not voice.
VOICE_FLOOR = 0.003
# A key-up needs at least this much voice to count as "voice sent". The carrier stays open about a second after
# speech (VOX hold), so a tap on the mic keys the link for a moment with no voice in it.
VOICE_MIN_MS = 300
# Voice offered up to this long before the transmitter keyed belongs to that key-up: the controller keys the PTT on
# its own tick, a moment after the first block is offered.
LEAD_SECONDS = 1.0
SILENT_DB = -120.0


def _db(peak: float) -> float:
    return 20.0 * math.log10(peak) if peak > 0 else SILENT_DB


@dataclass
class _Keyup:
    id: int
    started_at: float  # wall clock, seconds since the epoch
    started_mono: float
    voice_blocks: int = 0
    peak: float = 0.0
    keyed_ms: int = 0
    in_progress: bool = True

    def view(self) -> dict:
        voice_ms = self.voice_blocks * BLOCK_MS
        return {
            "id": self.id,
            "started_at": self.started_at,
            "keyed_ms": self.keyed_ms,
            "voice_ms": voice_ms,
            "peak_db": round(_db(self.peak), 1),
            "in_progress": self.in_progress,
            "result": "voice" if voice_ms >= VOICE_MIN_MS else "no_voice",
        }


class LinkKeyupLog:
    def __init__(self, kept: int = KEYUPS_KEPT) -> None:
        self._kept: deque[_Keyup] = deque(maxlen=kept)
        self._current: Optional[_Keyup] = None
        self._next_id = 1
        # Voice ms that went into key-ups since the process started. Unlike the kept list it never goes down when
        # an old key-up falls out, so a collector can poll it like a counter.
        self.total_voice_ms = 0
        # Voice offered while the transmitter was not keyed yet.
        self._lead_blocks = 0
        self._lead_peak = 0.0
        self._lead_last = float("-inf")

    def voice(self, block_peak: float, mono: float) -> None:
        """One block offered to the link, with its peak sample (0 to 1)."""
        if block_peak <= VOICE_FLOOR:
            return
        current = self._current
        if current is not None:
            current.voice_blocks += 1
            current.peak = max(current.peak, block_peak)
            self.total_voice_ms += BLOCK_MS
            return
        if mono - self._lead_last > LEAD_SECONDS:
            self._lead_blocks, self._lead_peak = 0, 0.0
        self._lead_blocks += 1
        self._lead_peak = max(self._lead_peak, block_peak)
        self._lead_last = mono

    def tick(self, transmitting: bool, mono: float, wall: float) -> None:
        """Follow the transmitter: a key-up starts when it keys and ends when it unkeys."""
        current = self._current
        if transmitting and current is None:
            current = _Keyup(self._next_id, wall, mono)
            self._next_id += 1
            if mono - self._lead_last <= LEAD_SECONDS:
                current.voice_blocks, current.peak = self._lead_blocks, self._lead_peak
                self.total_voice_ms += self._lead_blocks * BLOCK_MS
            self._lead_blocks, self._lead_peak, self._lead_last = 0, 0.0, float("-inf")
            self._current = current
            self._kept.append(current)
        if current is None:
            return
        current.keyed_ms = max(0, round((mono - current.started_mono) * 1000))
        if not transmitting:
            current.in_progress = False
            self._current = None

    def latest(self) -> Optional[dict]:
        """The newest key-up, in progress or not."""
        return self._kept[-1].view() if self._kept else None

    def snapshot(self) -> list[dict]:
        """Newest first."""
        return [keyup.view() for keyup in reversed(self._kept)]
