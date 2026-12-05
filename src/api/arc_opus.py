"""Optional libopus binder for Arc media (ADR 0010 Opus NB baseline).

Same ctypes approach as `spikes/arc_opus.py`. Returns None from `load_opus()`
when the shared library is missing so installs without libopus still run;
LPCM LAN remains available.
"""
from __future__ import annotations

import ctypes
import ctypes.util
from dataclasses import dataclass
from typing import Optional

FRAME_SAMPLES_8K_20MS = 160
APPLICATION_VOIP = 2048
OPUS_OK = 0


@dataclass
class OpusNb:
    """8 kHz narrowband Opus for 20 ms frames."""

    _lib: ctypes.CDLL
    _encoder: ctypes.c_void_p
    _decoder: ctypes.c_void_p
    _closed: bool = False

    def encode(self, pcm_le16: bytes) -> bytes:
        if self._closed:
            raise RuntimeError("opus closed")
        if len(pcm_le16) != FRAME_SAMPLES_8K_20MS * 2:
            raise ValueError("need 160 LE16 samples (20 ms at 8 kHz)")
        out = (ctypes.c_ubyte * 4000)()
        n = self._lib.opus_encode(
            self._encoder,
            ctypes.cast(pcm_le16, ctypes.POINTER(ctypes.c_int16)),
            FRAME_SAMPLES_8K_20MS,
            out,
            len(out),
        )
        if n < 0:
            raise RuntimeError(f"opus_encode failed: {n}")
        return bytes(out[:n])

    def decode(self, payload: bytes) -> bytes:
        if self._closed:
            raise RuntimeError("opus closed")
        pcm = (ctypes.c_int16 * FRAME_SAMPLES_8K_20MS)()
        n = self._lib.opus_decode(
            self._decoder,
            payload,
            len(payload),
            pcm,
            FRAME_SAMPLES_8K_20MS,
            0,
        )
        if n < 0:
            raise RuntimeError(f"opus_decode failed: {n}")
        return ctypes.string_at(ctypes.addressof(pcm), n * 2)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._lib.opus_encoder_destroy(self._encoder)
        self._lib.opus_decoder_destroy(self._decoder)


def _find_lib() -> Optional[ctypes.CDLL]:
    names = [
        ctypes.util.find_library("opus"),
        "libopus.dylib",
        "libopus.so.0",
        "libopus.so",
        "/opt/homebrew/lib/libopus.dylib",
        "/usr/local/lib/libopus.dylib",
        "/usr/lib/x86_64-linux-gnu/libopus.so.0",
        "/usr/lib/aarch64-linux-gnu/libopus.so.0",
    ]
    for name in names:
        if not name:
            continue
        try:
            return ctypes.CDLL(name)
        except OSError:
            continue
    return None


def load_opus(sample_rate: int = 8000) -> Optional[OpusNb]:
    """Open an Opus NB encoder/decoder, or None if libopus is unavailable."""
    if sample_rate != 8000:
        return None
    lib = _find_lib()
    if lib is None:
        return None
    lib.opus_encoder_create.restype = ctypes.c_void_p
    lib.opus_decoder_create.restype = ctypes.c_void_p
    lib.opus_encoder_destroy.argtypes = [ctypes.c_void_p]
    lib.opus_decoder_destroy.argtypes = [ctypes.c_void_p]
    lib.opus_encode.restype = ctypes.c_int
    lib.opus_decode.restype = ctypes.c_int

    err = ctypes.c_int()
    enc = lib.opus_encoder_create(sample_rate, 1, APPLICATION_VOIP, ctypes.byref(err))
    if err.value != OPUS_OK or not enc:
        return None
    dec = lib.opus_decoder_create(sample_rate, 1, ctypes.byref(err))
    if err.value != OPUS_OK or not dec:
        lib.opus_encoder_destroy(enc)
        return None
    return OpusNb(_lib=lib, _encoder=ctypes.c_void_p(enc), _decoder=ctypes.c_void_p(dec))
