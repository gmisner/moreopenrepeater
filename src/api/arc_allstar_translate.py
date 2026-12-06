"""Arc media ↔ AllStar USRP translate helpers (#393 phase 2–3).

Pure packet mapping for the Arc↔AllStar gateway lab. Never touches GPIO/PTT.
Lab uses LPCM16 @ 8 kHz / 20 ms frames so Arc payload size matches USRP.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from contracts.arc import ArcCodec, ArcMediaPacket
from link import usrp
from link.usrp import FRAME_BYTES, Packet as UsrpPacket, encode_unkey, encode_voice

FRAME_MS = 20


@dataclass
class TranslateState:
    """Mutable seq + key state for one gateway lab instance."""

    usrp_seq: int = 0
    arc_seq: int = 0
    arc_keyed: bool = False
    usrp_keyed: bool = False
    session_id: int = 1
    from_site_id: int = 1
    talkgroup_id: int = 0
    timestamp: int = 0
    # Outbound datagrams produced by path_death / helpers (tests inspect these).
    last_path_death_usrp: list[bytes] = field(default_factory=list)
    last_path_death_arc: list[ArcMediaPacket] = field(default_factory=list)

    def next_usrp_seq(self) -> int:
        self.usrp_seq = (self.usrp_seq + 1) & 0xFFFFFFFF
        return self.usrp_seq

    def next_arc_seq(self) -> int:
        self.arc_seq = (self.arc_seq + 1) & 0xFFFFFFFF
        return self.arc_seq

    def next_timestamp(self) -> int:
        self.timestamp = (self.timestamp + FRAME_MS) & 0xFFFFFFFF
        return self.timestamp


def arc_media_to_usrp(media: ArcMediaPacket, state: TranslateState) -> Optional[bytes]:
    """Map one Arc media datagram to a USRP datagram (or None if not voice-usable)."""
    if media.end and not media.keyup:
        state.arc_keyed = False
        return encode_unkey(state.next_usrp_seq())

    if media.codec is not ArcCodec.LPCM16_8K:
        return None
    if len(media.payload) != FRAME_BYTES:
        return None

    state.arc_keyed = True
    return encode_voice(state.next_usrp_seq(), media.payload)


def usrp_to_arc_media(packet: UsrpPacket, state: TranslateState) -> Optional[ArcMediaPacket]:
    """Map one USRP packet to Arc media (KEYUP voice or END unkey)."""
    if packet.type != usrp.TYPE_VOICE:
        return None

    if not packet.keyup:
        state.usrp_keyed = False
        return ArcMediaPacket(
            seq=state.next_arc_seq(),
            session_id=state.session_id,
            from_site_id=state.from_site_id,
            talkgroup_id=state.talkgroup_id,
            codec=ArcCodec.LPCM16_8K,
            frame_ms=FRAME_MS,
            timestamp=state.next_timestamp(),
            payload=b"",
            keyup=False,
            end=True,
        )

    if len(packet.audio) != FRAME_BYTES:
        return None

    state.usrp_keyed = True
    return ArcMediaPacket(
        seq=state.next_arc_seq(),
        session_id=state.session_id,
        from_site_id=state.from_site_id,
        talkgroup_id=state.talkgroup_id,
        codec=ArcCodec.LPCM16_8K,
        frame_ms=FRAME_MS,
        timestamp=state.next_timestamp(),
        payload=packet.audio,
        keyup=True,
        end=False,
    )


def path_death(state: TranslateState) -> tuple[list[bytes], list[ArcMediaPacket]]:
    """Unkey both faces when a path dies; never leave a stuck KEYUP grant."""
    usrp_out: list[bytes] = []
    arc_out: list[ArcMediaPacket] = []

    if state.arc_keyed or state.usrp_keyed:
        usrp_out.append(encode_unkey(state.next_usrp_seq()))
        arc_out.append(
            ArcMediaPacket(
                seq=state.next_arc_seq(),
                session_id=state.session_id,
                from_site_id=state.from_site_id,
                talkgroup_id=state.talkgroup_id,
                codec=ArcCodec.LPCM16_8K,
                frame_ms=FRAME_MS,
                timestamp=state.next_timestamp(),
                payload=b"",
                keyup=False,
                end=True,
            )
        )

    state.arc_keyed = False
    state.usrp_keyed = False
    state.last_path_death_usrp = list(usrp_out)
    state.last_path_death_arc = list(arc_out)
    return usrp_out, arc_out
