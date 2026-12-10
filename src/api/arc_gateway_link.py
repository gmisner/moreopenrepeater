"""Dedicated LinkAudio bridge for Arc legacy gateways (#393 / ADR 0012).

Each AllStar/DMR/EchoLink gateway gets its own mixer slot — never the shared
Arc peer bus (`set_arc`). Translate-only: RemoteKeyed + LinkAudio only; no GPIO/PTT.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Callable, Optional, Protocol

import numpy as np

from audio_io.patch import LinkAudio
from audio_io.resample import StreamResampler
from controller.events import RemoteKeyed
from link.usrp import FRAME_SAMPLES, RATE as USRP_RATE, encode_voice

FRAME_SECONDS = FRAME_SAMPLES / USRP_RATE

from .arc_peer import soft_limit
from .supervise import LoopGuard

_logger = logging.getLogger("moreopenrepeater.arc_gateway_link")


class _LinkEventSink(Protocol):
    def handle_link_event(self, event: object) -> None: ...

    @property
    def audio_output(self) -> object | None: ...


class _AudioOut(Protocol):
    def set_arc_allstar(self, link: Optional[LinkAudio]) -> None: ...

    def set_arc_dmr_gw(self, link: Optional[LinkAudio]) -> None: ...

    def set_arc_echolink(self, link: Optional[LinkAudio]) -> None: ...


OutputSetter = Callable[[object, Optional[LinkAudio]], None]


def _to_pcm(samples: np.ndarray) -> bytes:
    return (np.clip(samples, -1.0, 1.0) * 32767).astype("<i2").tobytes()


def _from_pcm(payload: bytes) -> np.ndarray:
    return np.frombuffer(payload, dtype="<i2").astype(np.float32) / 32768.0


class ArcGatewayLinkAudio:
    """One dedicated LinkAudio slot for an Arc↔legacy gateway."""

    def __init__(
        self,
        *,
        node_id: str,
        set_output: OutputSetter,
        rx_gain_db: float = 0.0,
        rx_ceiling: float = 0.95,
    ) -> None:
        self.node_id = node_id
        self._set_output = set_output
        self.rx_gain_db = rx_gain_db
        self.rx_ceiling = rx_ceiling
        self._service: Optional[_LinkEventSink] = None
        self._link: Optional[LinkAudio] = None
        self._to_usrp: Optional[StreamResampler] = None
        self._from_usrp: Optional[StreamResampler] = None
        self._send_task: Optional[asyncio.Task] = None
        self._send_usrp: Optional[Callable[[bytes], None]] = None
        self._seq = 0
        self.keyed = False
        self.attached = False

    def attach(self, service: _LinkEventSink, sample_rate: int) -> None:
        """Create LinkAudio and register it on the live mixer (default callers stay off).

        Idempotent when already attached to the same service at the same rate so
        Arc reconcile can call attach every few seconds without tearing the bus.
        """
        if (
            self.attached
            and self._service is service
            and self._link is not None
            and self._link.sample_rate == sample_rate
        ):
            return
        self.detach()
        self._service = service
        self._link = LinkAudio(sample_rate)
        self._to_usrp = StreamResampler(sample_rate, USRP_RATE)
        self._from_usrp = StreamResampler(USRP_RATE, sample_rate)
        self._seq = 0
        output = getattr(service, "audio_output", None)
        if output is not None:
            self._set_output(output, self._link)
        self.attached = True

    def detach(self) -> None:
        self.stop_sender()
        if self.keyed:
            self.set_keyed(False)
        if self._service is not None:
            output = getattr(self._service, "audio_output", None)
            if output is not None:
                self._set_output(output, None)
        self._service = None
        self._link = None
        self._to_usrp = None
        self._from_usrp = None
        self._send_usrp = None
        self.attached = False

    def start_sender(self, send_usrp: Callable[[bytes], None]) -> None:
        """Fan radio→USRP every 20 ms while the dedicated bus is attached."""
        self.stop_sender()
        if not self.attached or self._link is None or self._to_usrp is None:
            return
        self._send_usrp = send_usrp
        self._send_task = asyncio.create_task(self._send_loop())

    def stop_sender(self) -> None:
        task = self._send_task
        self._send_task = None
        if task is not None:
            task.cancel()

    def offer_usrp_pcm(self, pcm: bytes) -> None:
        """USRP voice (8 kHz LE16) → soft-limited LinkAudio RX."""
        if self._link is None or self._from_usrp is None or not pcm:
            return
        samples = soft_limit(_from_pcm(pcm), gain_db=self.rx_gain_db, ceiling=self.rx_ceiling)
        self._link.add_phone(self._from_usrp.process(samples))

    def set_keyed(self, keyed: bool) -> None:
        if keyed == self.keyed:
            return
        self.keyed = keyed
        service = self._service
        if service is None:
            return
        service.handle_link_event(RemoteKeyed(node_id=self.node_id, keyed=keyed))

    async def _send_loop(self) -> None:
        assert self._link is not None and self._to_usrp is not None
        loop = asyncio.get_running_loop()
        pending = np.zeros(0, dtype=np.float32)
        next_at = loop.time()
        guard = LoopGuard(f"Arc gateway {self.node_id} sender", _logger)
        while True:
            try:
                send = self._send_usrp
                link = self._link
                to_usrp = self._to_usrp
                if send is None or link is None or to_usrp is None:
                    return
                while (block := link.take_radio()) is not None:
                    pending = np.concatenate([pending, to_usrp.process(block)])
                while len(pending) >= FRAME_SAMPLES:
                    self._seq = (self._seq + 1) & 0xFFFFFFFF
                    send(encode_voice(self._seq, _to_pcm(pending[:FRAME_SAMPLES])))
                    pending = pending[FRAME_SAMPLES:]
            except Exception as error:  # noqa: BLE001
                guard.failed(error)
                pending = np.zeros(0, dtype=np.float32)
            else:
                guard.ok()
            next_at += FRAME_SECONDS
            await asyncio.sleep(max(0.0, next_at - loop.time()))


def set_arc_allstar_output(output: object, link: Optional[LinkAudio]) -> None:
    if hasattr(output, "set_arc_allstar"):
        output.set_arc_allstar(link)  # type: ignore[attr-defined]


def set_arc_dmr_gw_output(output: object, link: Optional[LinkAudio]) -> None:
    if hasattr(output, "set_arc_dmr_gw"):
        output.set_arc_dmr_gw(link)  # type: ignore[attr-defined]


def set_arc_echolink_output(output: object, link: Optional[LinkAudio]) -> None:
    if hasattr(output, "set_arc_echolink"):
        output.set_arc_echolink(link)  # type: ignore[attr-defined]
