"""Check an ALSA card is really there before PortAudio is asked to open it.

PortAudio lists the sound cards once, when it starts, and keeps that list. After a USB sound card drops and comes
back, the saved `(hw:N,M)` name is still in the list whether or not the card is. Opening a stream on a card that has
just vanished makes PortAudio's ALSA code fail both halves of the open and then hit an assertion
(`PaAlsaStream_Initialize`), which aborts the whole process instead of raising an error. For the core that means a
linked radio's USB dropout takes the repeater down with it.

The kernel's own view is `/sys/class/sound` (the container sees it, unlike `/proc/asound` and a `/dev/snd` that was
copied in when the container started). This asks it first and raises an ordinary error when the card is not there,
which the engines already treat as "audio would not open, try again later".
"""
from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Callable, Optional

# Where the kernel's sysfs is; tests point it at a made-up tree.
SYS_ROOT = Path("/")
SETTLE_SECONDS = 0.15

_HW = re.compile(r"\(hw:(\d+),(\d+)\)")


def card_and_device(name: object) -> Optional[tuple[int, int]]:
    """(card, device) from a PortAudio name like `USB Audio Device: - (hw:3,0)`, or None for anything else (the system
    default, a device index, a name without an ALSA address)."""
    if not isinstance(name, str):
        return None
    match = _HW.search(name)
    return (int(match.group(1)), int(match.group(2))) if match else None


def _present(card: int, device: int, direction: str, sound: Path) -> bool:
    return (sound / f"card{card}").exists() and (sound / f"pcmC{card}D{device}{direction}").exists()


def ensure_cards_present(
    device: object,
    *,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Raise RuntimeError if the input or output card in `device` (a name, or an (input, output) pair) is not there.

    It has to be there on two looks a moment apart, so a card that is in the middle of coming back (its entries appear
    before it can be opened) is not opened half-made. Passes without looking when this machine has no
    `/sys/class/sound` at all (not Linux, or a sandbox), since then there is nothing to check against."""
    sound = SYS_ROOT / "sys/class/sound"
    if not sound.is_dir():
        return
    input_device, output_device = device if isinstance(device, tuple) else (device, device)
    wanted = []
    for name, direction in ((input_device, "c"), (output_device, "p")):
        found = card_and_device(name)
        if found is not None:
            wanted.append((found[0], found[1], direction, name))
    if not wanted:
        return
    for attempt in range(2):
        if attempt:
            sleep(SETTLE_SECONDS)
        for card, number, direction, name in wanted:
            if not _present(card, number, direction, sound):
                raise RuntimeError(
                    f"sound card {card} is not there ({name}): USB unplug or a reset in progress, not opening it"
                )
