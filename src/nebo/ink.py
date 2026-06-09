"""Decode BINK binary ink files into Stroke/Point objects."""

from __future__ import annotations

import struct

from nebo.model import Point, Stroke

# mm per int16 delta unit for freedraw strokes
_DELTA_SCALE: float = 0.001


def decode_ink(data: bytes) -> list[Stroke]:
    """Decode a BINK file into a list of Stroke objects."""
    assert data[:4] == b"BINK", f"bad magic: {data[:4]!r}"

    # Blank pages are exactly the fixed header size with no stroke data.
    if len(data) <= 213:
        return []

    # Detect stroke type: dot/text strokes store float32 absolute XY pairs
    # with a small u32 count at bytes 193-196. Freedraw strokes store float32
    # mm anchors there (values > 100 as u32).
    count_or_anchor_y = struct.unpack_from("<I", data, 193)[0]
    if count_or_anchor_y < 100:
        return [_decode_dot(data)]

    stroke_count = data[173]
    strokes: list[Stroke] = []

    # First stroke: header in the per-page metadata block (bytes 168-212).
    ax = struct.unpack_from("<f", data, 189)[0]
    ay = struct.unpack_from("<f", data, 193)[0]
    n = struct.unpack_from("<H", data, 203)[0]

    cursor = 213
    strokes.append(_decode_freedraw(data, cursor, n, ax, ay))
    cursor += n * 5

    # Additional strokes: compact 30-byte per-stroke header.
    for _ in range(stroke_count - 1):
        ax2 = struct.unpack_from("<f", data, cursor + 6)[0]
        ay2 = struct.unpack_from("<f", data, cursor + 10)[0]
        n2 = struct.unpack_from("<H", data, cursor + 20)[0]
        cursor += 30
        strokes.append(_decode_freedraw(data, cursor, n2, ax2, ay2))
        cursor += n2 * 5

    return strokes


def _decode_dot(data: bytes) -> Stroke:
    """Decode a dot/text stroke stored as float32 absolute XY pairs."""
    count = struct.unpack_from("<I", data, 193)[0]
    points: list[Point] = []
    for i in range(count):
        x = struct.unpack_from("<f", data, 197 + i * 8)[0]
        y = struct.unpack_from("<f", data, 197 + i * 8 + 4)[0]
        points.append(Point(x, y))
    return Stroke(points)


def _decode_freedraw(data: bytes, offset: int, n: int, ax: float, ay: float) -> Stroke:
    """Decode one freedraw stroke from block-layout delta-encoded int16 samples."""
    # Block layout: first N i16 = X deltas, next N i16 = Y deltas, next N u8 = force.
    x_base = offset
    y_base = offset + n * 2
    f_base = offset + n * 4

    points: list[Point] = []
    cx, cy = ax, ay
    for i in range(n):
        dx = struct.unpack_from("<h", data, x_base + i * 2)[0]
        dy = struct.unpack_from("<h", data, y_base + i * 2)[0]
        force = data[f_base + i]
        cx += dx * _DELTA_SCALE
        cy += dy * _DELTA_SCALE
        points.append(Point(cx, cy, force))

    return Stroke(points)
