"""Next wall-clock time at fixed minutes past the hour (top / bottom of hour)."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Sequence

# Tim's presets: :00 and :30. Other marks are allowed for tests / future UI.
TOP_OF_HOUR = (0,)
BOTTOM_OF_HOUR = (30,)
TOP_AND_BOTTOM = (0, 30)


def next_clock_mark(after: datetime, marks: Sequence[int]) -> datetime:
    """Earliest local time strictly after `after` whose minute is in `marks` (second=0)."""
    cleaned = sorted({int(m) % 60 for m in marks})
    if not cleaned:
        raise ValueError("marks must include at least one minute past the hour")
    hour_start = after.replace(minute=0, second=0, microsecond=0)
    for hour_offset in range(0, 24 * 8 + 2):
        base = hour_start + timedelta(hours=hour_offset)
        for minute in cleaned:
            candidate = base + timedelta(minutes=minute)
            if candidate > after:
                return candidate
    raise RuntimeError("next_clock_mark: no candidate within search window")
