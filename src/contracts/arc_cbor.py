"""Minimal CBOR encode/decode for Arc signaling maps (ADR 0010).

Draft helper only. Supports the JSON-shaped values `model_dump(mode=\"json\")`
produces: null, bool, int, float, str, list, dict with string keys. Bytes are
allowed for completeness. Not a full RFC 8949 implementation.
"""
from __future__ import annotations

import struct
from typing import Any


class CborError(ValueError):
    pass


def dumps(value: Any) -> bytes:
    return _encode(value)


def loads(data: bytes) -> Any:
    value, offset = _decode(data, 0)
    if offset != len(data):
        raise CborError("trailing bytes after CBOR value")
    return value


def _encode(value: Any) -> bytes:
    if value is None:
        return b"\xf6"
    if value is False:
        return b"\xf4"
    if value is True:
        return b"\xf5"
    if isinstance(value, bool):  # pragma: no cover - bool is subclass of int
        return b"\xf5" if value else b"\xf4"
    if isinstance(value, int) and not isinstance(value, bool):
        if value >= 0:
            return _uint(0, value)
        return _uint(1, -1 - value)
    if isinstance(value, float):
        return b"\xfb" + struct.pack(">d", value)
    if isinstance(value, str):
        raw = value.encode("utf-8")
        return _uint(3, len(raw)) + raw
    if isinstance(value, (bytes, bytearray)):
        raw = bytes(value)
        return _uint(2, len(raw)) + raw
    if isinstance(value, list):
        out = bytearray(_uint(4, len(value)))
        for item in value:
            out.extend(_encode(item))
        return bytes(out)
    if isinstance(value, dict):
        out = bytearray(_uint(5, len(value)))
        for key, item in value.items():
            if not isinstance(key, str):
                raise CborError("Arc CBOR maps require string keys")
            out.extend(_encode(key))
            out.extend(_encode(item))
        return bytes(out)
    raise CborError(f"unsupported Arc CBOR type: {type(value).__name__}")


def _uint(major: int, value: int) -> bytes:
    if value < 0:
        raise CborError("unsigned value must be >= 0")
    if value < 24:
        return bytes([(major << 5) | value])
    if value < 256:
        return bytes([(major << 5) | 24, value])
    if value < 65536:
        return bytes([(major << 5) | 25]) + struct.pack(">H", value)
    if value < 2**32:
        return bytes([(major << 5) | 26]) + struct.pack(">I", value)
    return bytes([(major << 5) | 27]) + struct.pack(">Q", value)


def _decode(data: bytes, offset: int) -> tuple[Any, int]:
    if offset >= len(data):
        raise CborError("unexpected end of CBOR data")
    initial = data[offset]
    offset += 1
    major = initial >> 5
    additional = initial & 0x1F
    # Major 7 (simple/float) does not use the integer-length encoding.
    if major == 7:
        if additional == 20:
            return False, offset
        if additional == 21:
            return True, offset
        if additional == 22:
            return None, offset
        if additional == 27:
            end = offset + 8
            if end > len(data):
                raise CborError("truncated CBOR float")
            return struct.unpack(">d", data[offset:end])[0], end
        raise CborError(f"unsupported simple/float additional {additional}")
    value, offset = _read_length(data, offset, additional)
    if major == 0:
        return value, offset
    if major == 1:
        return -1 - value, offset
    if major == 2:
        end = offset + value
        if end > len(data):
            raise CborError("truncated CBOR bytes")
        return data[offset:end], end
    if major == 3:
        end = offset + value
        if end > len(data):
            raise CborError("truncated CBOR text")
        return data[offset:end].decode("utf-8"), end
    if major == 4:
        items = []
        for _ in range(value):
            item, offset = _decode(data, offset)
            items.append(item)
        return items, offset
    if major == 5:
        mapping: dict[str, Any] = {}
        for _ in range(value):
            key, offset = _decode(data, offset)
            item, offset = _decode(data, offset)
            if not isinstance(key, str):
                raise CborError("Arc CBOR maps require string keys")
            mapping[key] = item
        return mapping, offset
    raise CborError(f"unsupported CBOR major type {major}")


def _read_length(data: bytes, offset: int, additional: int) -> tuple[int, int]:
    if additional < 24:
        return additional, offset
    if additional == 24:
        if offset >= len(data):
            raise CborError("truncated CBOR length")
        return data[offset], offset + 1
    if additional == 25:
        end = offset + 2
        if end > len(data):
            raise CborError("truncated CBOR length")
        return struct.unpack(">H", data[offset:end])[0], end
    if additional == 26:
        end = offset + 4
        if end > len(data):
            raise CborError("truncated CBOR length")
        return struct.unpack(">I", data[offset:end])[0], end
    if additional == 27:
        end = offset + 8
        if end > len(data):
            raise CborError("truncated CBOR length")
        return struct.unpack(">Q", data[offset:end])[0], end
    raise CborError(f"unsupported CBOR additional info {additional}")
