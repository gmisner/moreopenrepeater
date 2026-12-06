"""Arc site-to-site contracts (ADR 0010, issue #393).

Draft data and codecs only. Nothing in production imports this module yet, so
it cannot change core, audio or PTT behavior.

Two shapes:

- **Media** — fixed binary UDP framing (`ARC1` eye + media subheader + Opus/PCM).
- **Signaling** — control / presence / telemetry bodies as versioned maps
  (JSON in fixtures and debug; CBOR on the wire per ADR 0010). Field names
  align with Stage 2 header ideas (`schema_version`, `message_id`, `boot_id`,
  `seq`, `correlation_id`, `request_id`) plus Arc site and service fields.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass
from enum import Enum, IntEnum, IntFlag
from typing import Annotated, Any, ClassVar, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator, model_validator

from .common import CODE_PATTERN, ID_PATTERN, UtcDatetime

ARC_SCHEMA_VERSION = 1
ARC_MAGIC = b"ARC1"
ARC_HEADER_VERSION = 1

COMMON_HEADER = struct.Struct(">4sBBHII")  # 16 bytes
MEDIA_SUBHEADER = struct.Struct(">IIBBHI")  # 16 bytes after common
COMMON_HEADER_SIZE = COMMON_HEADER.size
MEDIA_HEADER_SIZE = COMMON_HEADER_SIZE + MEDIA_SUBHEADER.size

SITE_REF_PATTERN = r"^[A-Za-z0-9._:-]{1,64}$"
METHOD_PATTERN = CODE_PATTERN


class ArcPlane(IntEnum):
    MEDIA = 1
    CONTROL = 2
    PRESENCE = 3
    TELEMETRY = 4


class ArcFlags(IntFlag):
    NONE = 0
    KEYUP = 1 << 0
    END = 1 << 1
    ENCRYPTED = 1 << 2
    FRAGMENT = 1 << 3
    RELIABLE = 1 << 4


class ArcCodec(IntEnum):
    LPCM16_8K = 1
    OPUS_NB = 2
    OPUS_WB = 3


class ServiceClass(str, Enum):
    AMATEUR = "amateur"
    GMRS = "gmrs"
    COMMERCIAL = "commercial"
    OTHER = "other"


class LinkMode(str, Enum):
    TRANSCEIVE = "transceive"
    MONITOR = "monitor"


def voice_link_allowed(service_class: ServiceClass) -> bool:
    """GMRS mode refuses Arc voice interconnect (ADR 0010 / docs/gmrs.md)."""
    return service_class is not ServiceClass.GMRS


@dataclass(frozen=True)
class ArcCommonHeader:
    plane: ArcPlane
    flags: ArcFlags
    seq: int
    session_id: int
    header_version: int = ARC_HEADER_VERSION

    def pack(self) -> bytes:
        return COMMON_HEADER.pack(
            ARC_MAGIC,
            self.header_version & 0xFF,
            int(self.plane) & 0xFF,
            int(self.flags) & 0xFFFF,
            self.seq & 0xFFFFFFFF,
            self.session_id & 0xFFFFFFFF,
        )


def parse_common_header(data: bytes) -> Optional[ArcCommonHeader]:
    if len(data) < COMMON_HEADER_SIZE:
        return None
    magic, version, plane, flags, seq, session_id = COMMON_HEADER.unpack_from(data)
    if magic != ARC_MAGIC or version != ARC_HEADER_VERSION:
        return None
    try:
        return ArcCommonHeader(
            plane=ArcPlane(plane),
            flags=ArcFlags(flags),
            seq=seq,
            session_id=session_id,
            header_version=version,
        )
    except ValueError:
        return None


@dataclass(frozen=True)
class ArcMediaPacket:
    """One media datagram: common header + media subheader + payload."""

    seq: int
    session_id: int
    from_site_id: int
    talkgroup_id: int
    codec: ArcCodec
    frame_ms: int
    timestamp: int
    payload: bytes
    keyup: bool = False
    end: bool = False
    encrypted: bool = False

    def flags(self) -> ArcFlags:
        flags = ArcFlags.NONE
        if self.keyup:
            flags |= ArcFlags.KEYUP
        if self.end:
            flags |= ArcFlags.END
        if self.encrypted:
            flags |= ArcFlags.ENCRYPTED
        return flags

    def pack(self) -> bytes:
        if self.frame_ms < 1 or self.frame_ms > 255:
            raise ValueError("frame_ms must fit in a u8 and be >= 1")
        if len(self.payload) > 0xFFFF:
            raise ValueError("payload_len must fit in a u16")
        common = ArcCommonHeader(
            plane=ArcPlane.MEDIA,
            flags=self.flags(),
            seq=self.seq,
            session_id=self.session_id,
        )
        sub = MEDIA_SUBHEADER.pack(
            self.from_site_id & 0xFFFFFFFF,
            self.talkgroup_id & 0xFFFFFFFF,
            int(self.codec) & 0xFF,
            self.frame_ms & 0xFF,
            len(self.payload) & 0xFFFF,
            self.timestamp & 0xFFFFFFFF,
        )
        return common.pack() + sub + self.payload


def parse_media_packet(data: bytes) -> Optional[ArcMediaPacket]:
    common = parse_common_header(data)
    if common is None or common.plane is not ArcPlane.MEDIA:
        return None
    if len(data) < MEDIA_HEADER_SIZE:
        return None
    from_site_id, talkgroup_id, codec, frame_ms, payload_len, timestamp = MEDIA_SUBHEADER.unpack_from(
        data, COMMON_HEADER_SIZE
    )
    payload = data[MEDIA_HEADER_SIZE:]
    if len(payload) != payload_len:
        return None
    try:
        return ArcMediaPacket(
            seq=common.seq,
            session_id=common.session_id,
            from_site_id=from_site_id,
            talkgroup_id=talkgroup_id,
            codec=ArcCodec(codec),
            frame_ms=frame_ms,
            timestamp=timestamp,
            payload=payload,
            keyup=bool(common.flags & ArcFlags.KEYUP),
            end=bool(common.flags & ArcFlags.END),
            encrypted=bool(common.flags & ArcFlags.ENCRYPTED),
        )
    except ValueError:
        return None


class ArcSignalBase(BaseModel):
    """Common fields on every Arc signaling body (control / presence / telemetry)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    SCHEMA_VERSION: ClassVar[int] = ARC_SCHEMA_VERSION

    schema_version: int = Field(ge=1)
    message_id: str = Field(pattern=ID_PATTERN)
    emitted_at: UtcDatetime
    boot_id: str = Field(pattern=ID_PATTERN)
    seq: int = Field(ge=0)
    from_site: str = Field(pattern=SITE_REF_PATTERN)
    to_site: str = Field(pattern=SITE_REF_PATTERN)
    service_class: ServiceClass
    plane: Literal["control", "presence", "telemetry"]
    method: str = Field(pattern=METHOD_PATTERN, max_length=80)
    correlation_id: Optional[str] = Field(default=None, pattern=ID_PATTERN)
    request_id: Optional[str] = Field(default=None, pattern=ID_PATTERN)
    session_id: Optional[int] = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _schema_version_matches(self) -> "ArcSignalBase":
        if self.schema_version != self.SCHEMA_VERSION:
            raise ValueError(
                f"{type(self).__name__} is schema version {self.SCHEMA_VERSION}, got {self.schema_version}"
            )
        return self


class MediaOffer(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    codecs: list[Literal["opus_nb", "opus_wb", "lpcm16_8k"]] = Field(min_length=1, max_length=8)
    frame_ms: int = Field(default=20, ge=5, le=60)


class SessionHello(ArcSignalBase):
    plane: Literal["control"] = "control"
    method: Literal["session.hello"] = "session.hello"
    site_id: int = Field(ge=0, le=0xFFFFFFFF)
    # Wire major (ADR 0011 §11). Differing majors → session.reject version.unsupported.
    arc_version: int = Field(default=ARC_SCHEMA_VERSION, ge=1, le=255)
    media_offer: MediaOffer
    capabilities: list[str] = Field(default_factory=list, max_length=32)


class SessionAccept(ArcSignalBase):
    plane: Literal["control"] = "control"
    method: Literal["session.accept"] = "session.accept"
    session_id: int = Field(ge=0)
    codec: Literal["opus_nb", "opus_wb", "lpcm16_8k"]
    frame_ms: int = Field(default=20, ge=5, le=60)

    @model_validator(mode="after")
    def _reply_fields(self) -> "SessionAccept":
        if self.request_id is None:
            raise ValueError("session.accept must set request_id")
        return self


class SessionReject(ArcSignalBase):
    plane: Literal["control"] = "control"
    method: Literal["session.reject"] = "session.reject"
    reason: str = Field(pattern=CODE_PATTERN, max_length=80)

    @model_validator(mode="after")
    def _reply_fields(self) -> "SessionReject":
        if self.request_id is None:
            raise ValueError("session.reject must set request_id")
        return self


class LinkConnect(ArcSignalBase):
    plane: Literal["control"] = "control"
    method: Literal["link.connect"] = "link.connect"
    mode: LinkMode = LinkMode.TRANSCEIVE
    talkgroup_id: int = Field(default=0, ge=0, le=0xFFFFFFFF)
    media_offer: Optional[MediaOffer] = None

    @model_validator(mode="after")
    def _gmrs_refuses_voice(self) -> "LinkConnect":
        if not voice_link_allowed(self.service_class):
            raise ValueError("gmrs_wireline_forbidden")
        return self


class LinkDisconnect(ArcSignalBase):
    plane: Literal["control"] = "control"
    method: Literal["link.disconnect"] = "link.disconnect"
    talkgroup_id: int = Field(default=0, ge=0, le=0xFFFFFFFF)


class LinkDisconnectAll(ArcSignalBase):
    plane: Literal["control"] = "control"
    method: Literal["link.disconnect_all"] = "link.disconnect_all"


class TalkgroupJoin(ArcSignalBase):
    plane: Literal["control"] = "control"
    method: Literal["tg.join"] = "tg.join"
    talkgroup_id: int = Field(ge=1, le=0xFFFFFFFF)
    static: bool = False

    @model_validator(mode="after")
    def _gmrs_refuses_voice(self) -> "TalkgroupJoin":
        if not voice_link_allowed(self.service_class):
            raise ValueError("gmrs_wireline_forbidden")
        return self


class TalkgroupLeave(ArcSignalBase):
    plane: Literal["control"] = "control"
    method: Literal["tg.leave"] = "tg.leave"
    talkgroup_id: int = Field(ge=1, le=0xFFFFFFFF)


class PresenceAnnounce(ArcSignalBase):
    plane: Literal["presence"] = "presence"
    method: Literal["presence.announce"] = "presence.announce"
    online: bool = True
    site_id: int = Field(ge=0, le=0xFFFFFFFF)
    endpoints: list[str] = Field(default_factory=list, max_length=8)
    capabilities: list[str] = Field(default_factory=list, max_length=32)
    voice_link_allowed: bool = True

    @model_validator(mode="after")
    def _voice_flag_matches_service(self) -> "PresenceAnnounce":
        allowed = voice_link_allowed(self.service_class)
        if self.voice_link_allowed and not allowed:
            raise ValueError("presence cannot advertise voice_link_allowed under gmrs")
        return self


class TelemetryReading(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,31}$", max_length=32)
    value: float
    unit: str = Field(default="", max_length=16)


class TelemetryReport(ArcSignalBase):
    """Site facts — not voice. GPS/position optional."""

    plane: Literal["telemetry"] = "telemetry"
    method: Literal["telemetry.report"] = "telemetry.report"
    status_text: str = Field(default="", max_length=120)
    frequency_mhz: Optional[float] = Field(default=None, gt=0, lt=10000)
    tone_hz: Optional[float] = Field(default=None, ge=0, le=300)
    latitude: Optional[float] = Field(default=None, ge=-90, le=90)
    longitude: Optional[float] = Field(default=None, ge=-180, le=180)
    readings: list[TelemetryReading] = Field(default_factory=list, max_length=32)

    @field_validator("status_text")
    @classmethod
    def _strip_status(cls, value: str) -> str:
        return value.strip()


ArcSignal = Annotated[
    Union[
        SessionHello,
        SessionAccept,
        SessionReject,
        LinkConnect,
        LinkDisconnect,
        LinkDisconnectAll,
        TalkgroupJoin,
        TalkgroupLeave,
        PresenceAnnounce,
        TelemetryReport,
    ],
    Field(discriminator="method"),
]

arc_signal_adapter: TypeAdapter[Any] = TypeAdapter(ArcSignal)


def parse_arc_signal(data: dict[str, Any]) -> Any:
    """Parse a signaling map (from JSON fixtures or decoded CBOR)."""
    return arc_signal_adapter.validate_python(data)


def arc_signal_to_debug_json(message: ArcSignalBase) -> str:
    """Pretty JSON for debug builds and fixtures — not the production wire form."""
    return message.model_dump_json(indent=2)


def encode_arc_signal_cbor(message: ArcSignalBase) -> bytes:
    """CBOR body for control/presence/telemetry (ADR 0010 wire form)."""
    from .arc_cbor import dumps

    return dumps(message.model_dump(mode="json"))


def decode_arc_signal_cbor(data: bytes) -> Any:
    """Decode a CBOR signaling body into a typed Arc message."""
    from .arc_cbor import loads

    value = loads(data)
    if not isinstance(value, dict):
        raise ValueError("Arc signaling CBOR must be a map")
    return parse_arc_signal(value)
