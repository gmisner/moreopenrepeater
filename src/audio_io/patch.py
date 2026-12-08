"""Audio crossing between the radio (audio worker thread) and a phone call
(event loop), both at the processing sample rate.

Each 20 ms radio block goes to the phone side, and the same amount of phone
audio comes back to be transmitted. The two sides run on different clocks
(the sound card's and the network's), so each direction is a small FIFO:

  - radio -> phone keeps only the newest few blocks, so a sender that fell
    behind catches up instead of building delay.
  - phone -> radio waits for a little audio to build up before playing
    (and again after running dry), which absorbs network jitter, and drops
    the oldest audio past a limit.

deque append/popleft are atomic in CPython; `_pending` and `_primed` are
only touched from the audio thread.
"""
from __future__ import annotations

import collections
import time
from typing import Callable, Optional

import numpy as np

MAX_RADIO_BLOCKS = 3
PRIME_SECONDS = 0.06
MAX_PHONE_SECONDS = 0.5


class PatchAudio:
    def __init__(
        self, sample_rate: int, max_radio_blocks: int = MAX_RADIO_BLOCKS, clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """`max_radio_blocks` is how late the other side may run before radio audio is thrown away. A pump on
        a busy event loop needs more than the default (api.link_radio asks for more). `clock` stamps the last block
        the pump took, so diagnostics can say how long ago audio last crossed."""
        self.sample_rate = sample_rate
        self._clock = clock
        self._max_radio_blocks = max_radio_blocks
        self._to_phone: "collections.deque[np.ndarray]" = collections.deque(maxlen=max_radio_blocks)
        self._from_phone: "collections.deque[np.ndarray]" = collections.deque()
        # Samples in _from_phone = added - dropped - consumed; each counter
        # has a single writer thread, since `+=` isn't atomic.
        self._added = 0
        self._dropped = 0
        self._consumed = 0
        # Radio blocks pushed out of the full _to_phone FIFO before the phone side took them (audio thread only).
        self._overwritten = 0
        # Radio blocks the other side took, and when it last took one (event loop only). Zero overwritten and zero
        # dropped means little unless this shows audio did cross.
        self._moved = 0
        self._last_moved: Optional[float] = None
        self._pending = np.zeros(0, dtype=np.float32)
        self._primed = False

    @property
    def _queued(self) -> int:
        return self._added - self._dropped - self._consumed

    def stats(self) -> dict:
        """How full each direction is and what it threw away, for diagnostics. Read from any thread: the numbers
        can be a block apart from each other, never blocking either side."""
        rate = self.sample_rate
        return {
            "radio_blocks_waiting": len(self._to_phone),
            "radio_blocks_overwritten": self._overwritten,
            "radio_blocks_moved": self._moved,
            "radio_last_moved_at": self._last_moved,
            "phone_ms_queued": round(1000 * max(0, self._queued) / rate, 1),
            "phone_ms_dropped": round(1000 * self._dropped / rate, 1),
            "phone_ms_played": round(1000 * self._consumed / rate, 1),
        }

    # -- event loop side ----------------------------------------------------

    def take_radio(self) -> Optional[np.ndarray]:
        """The oldest radio block not yet sent to the phone, or None."""
        try:
            block = self._to_phone.popleft()
        except IndexError:
            return None
        self._moved += 1
        self._last_moved = self._clock()
        return block

    def add_phone(self, samples: np.ndarray) -> None:
        samples = np.asarray(samples, dtype=np.float32)
        self._from_phone.append(samples)
        self._added += len(samples)
        while self._queued > MAX_PHONE_SECONDS * self.sample_rate and len(self._from_phone) > 1:
            try:
                self._dropped += len(self._from_phone.popleft())
            except IndexError:  # the audio thread took it first
                break

    # -- audio thread side --------------------------------------------------

    def exchange(self, radio: np.ndarray, carrier: bool) -> np.ndarray:
        """Hand over one radio block (silence unless a user is transmitting)
        and get the same number of phone samples back."""
        self._offer(radio, carrier)
        n = len(radio)
        if not self._primed:
            if self._queued + len(self._pending) < PRIME_SECONDS * self.sample_rate:
                return np.zeros(n, dtype=np.float32)
            self._primed = True
        while len(self._pending) < n:
            try:
                chunk = self._from_phone.popleft()
            except IndexError:
                break
            self._consumed += len(chunk)
            self._pending = np.concatenate([self._pending, chunk])
        out = np.zeros(n, dtype=np.float32)
        take = min(n, len(self._pending))
        out[:take] = self._pending[:take]
        self._pending = self._pending[take:]
        if take < n:
            self._primed = False
        return out

    def _offer(self, radio: np.ndarray, carrier: bool) -> None:
        self._push_radio(radio.copy() if carrier else np.zeros_like(radio))

    def _push_radio(self, block: np.ndarray) -> None:
        # Counts one too many if the event loop takes a block between the check and the append.
        if len(self._to_phone) >= self._max_radio_blocks:
            self._overwritten += 1
        self._to_phone.append(block)


class LinkAudio(PatchAudio):
    """The same crossing for an AllStar node's audio (the "phone" side is
    the node). Radio blocks go over only while there's a signal, since the
    node treats audio arriving as its receiver being keyed."""

    def _offer(self, radio: np.ndarray, carrier: bool) -> None:
        if carrier:
            self._push_radio(radio.copy())
