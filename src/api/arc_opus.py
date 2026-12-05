"""Optional libopus binder for Arc media (ADR 0010).

Supports Opus NB (8 kHz) and Opus WB (16 kHz), 20 ms frames. Returns None
from `load_opus()` when the shared library is missing or the rate is
unsupported so installs without libopus still run; LPCM LAN remains available.
"""
from __future__ import annotations

import ctypes
import ctypes.util
from dataclasses import dataclass
from typing import Optional

FRAME_SAMPLES_8K_20MS = 160
FRAME_SAMPLES_16K_20MS = 320
APPLICATION_VOIP = 2048
OPUS_OK = 0

_FRAME_SAMPLES = {
    8000: FRAME_SAMPLES_8K_20MS,
    16000: FRAME_SAMPLES_16K_20MS,
}


@dataclass
class OpusCodec:
    """Mono Opus encoder/decoder for a fixed sample rate and 20 ms frames."""

    sample_rate: int
    frame_samples: int
    _lib: ctypes.CDLL
    _encoder: ctypes.c_void_p
    _decoder: ctypes.c_void_p
    _closed: bool = False

    def encode(self, pcm_le16: bytes) -> bytes:
        if self._closed:
            raise RuntimeError("opus closed")
        if len(pcm_le16) != self.frame_samples * 2:
            raise ValueError(f"need {self.frame_samples} LE16 samples (20 ms at {self.sample_rate} Hz)")
        out = (ctypes.c_ubyte * 4000)()
        n = self._lib.opus_encode(
            self._encoder,
            ctypes.cast(pcm_le16, ctypes.POINTER(ctypes.c_int16)),
            self.frame_samples,
            out,
            len(out),
        )
        if n < 0:
            raise RuntimeError(f"opus_encode failed: {n}")
        return bytes(out[:n])

    def decode(self, payload: bytes) -> bytes:
        if self._closed:
            raise RuntimeError("opus closed")
        pcm = (ctypes.c_int16 * self.frame_samples)()
        n = self._lib.opus_decode(
            self._decoder,
            payload,
            len(payload),
            pcm,
            self.frame_samples,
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


# Back-compat alias used by earlier Arc slices / tests.
OpusNb = OpusCodec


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


def load_opus(sample_rate: int = 8000) -> Optional[OpusCodec]:
    """Open an Opus encoder/decoder at 8 kHz (NB) or 16 kHz (WB), or None."""
    frame_samples = _FRAME_SAMPLES.get(sample_rate)
    if frame_samples is None:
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
    return OpusCodec(
        sample_rate=sample_rate,
        frame_samples=frame_samples,
        _lib=lib,
        _encoder=ctypes.c_void_p(enc),
        _decoder=ctypes.c_void_p(dec),
    )
