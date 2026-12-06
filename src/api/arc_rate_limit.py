"""Per-peer sliding-window rate limits for Arc (ADR 0011 §23).

Bound handshakes / media. On sustained violation the transport disconnects;
never answers abuse by keying RF.
"""
from __future__ import annotations

import time
from collections import deque
from typing import Deque, Optional


class SlidingWindowLimiter:
    """Allow at most ``limit`` events inside ``window_seconds``."""

    def __init__(self, *, limit: int, window_seconds: float) -> None:
        self.limit = max(1, int(limit))
        self.window_seconds = max(0.05, float(window_seconds))
        self._times: Deque[float] = deque()
        self.violations = 0

    def allow(self, now: Optional[float] = None) -> bool:
        now = time.monotonic() if now is None else now
        cutoff = now - self.window_seconds
        while self._times and self._times[0] < cutoff:
            self._times.popleft()
        if len(self._times) >= self.limit:
            self.violations += 1
            return False
        self._times.append(now)
        return True

    def reset(self) -> None:
        self._times.clear()
        self.violations = 0
