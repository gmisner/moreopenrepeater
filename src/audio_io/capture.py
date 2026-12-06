"""A one-off recording straight from a sound card's input, with no engine.

For the troubleshooter's raw RX sample (#440): the caller releases the live
engine first so the card is free, records a few seconds here on a worker
thread, then reopens the engine. Input only: nothing here can key a radio.
"""
from __future__ import annotations

import queue
import time
from typing import Callable, Optional

import numpy as np

from .receiver import InputStream

BLOCK_SECONDS = 0.02
# How long past `seconds` to keep waiting for blocks before giving up on the rest.
GRACE_SECONDS = 1.0


def capture_input(
    device: Optional[str],
    seconds: float,
    sample_rate: int,
    *,
    stream_factory: Callable[..., InputStream] = InputStream,
) -> tuple[np.ndarray, int]:
    """Record `seconds` from `device` (None: the system default input).

    Returns mono float32 samples and the rate they were recorded at, which is
    the device's own rate when it won't take `sample_rate`.
    """
    if seconds <= 0:
        raise ValueError("capture length must be positive")
    blocks: "queue.Queue[np.ndarray]" = queue.Queue(maxsize=int(seconds / BLOCK_SECONDS) + 50)
    stream = stream_factory(sample_rate, int(sample_rate * BLOCK_SECONDS), blocks, device=device)
    rate = stream.sample_rate
    wanted = int(rate * seconds)
    collected: list[np.ndarray] = []
    got = 0
    stream.start()
    try:
        deadline = time.monotonic() + seconds + GRACE_SECONDS
        while got < wanted:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            try:
                block = blocks.get(timeout=min(0.25, remaining))
            except queue.Empty:
                continue
            mono = np.asarray(block, dtype=np.float32).reshape(-1)
            collected.append(mono)
            got += len(mono)
    finally:
        stream.stop()
    samples = np.concatenate(collected)[:wanted] if collected else np.zeros(0, dtype=np.float32)
    return samples, rate
