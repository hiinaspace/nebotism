"""Decode BINK binary ink files into Stroke/Point objects."""

from __future__ import annotations

import math
import struct

from nebo.model import Point, Stroke

# mm per int16 delta unit for freedraw strokes
_DELTA_SCALE: float = 0.001

# Magic bytes at offset +16 of every valid compact stroke header.
_HDR_MAGIC = b"\x49\x0c"

# Recognition-section marker (23-byte unique prefix).  The 7-byte core alone
# can appear by coincidence inside stroke force data; the label that immediately
# follows it never does.
_RECOG_MARKER = b"\x00\x00\x00\x10\x00\x00\x00active-pen-input"

# Maximum reasonable delta per sample (10 mm).  Values beyond this appear as
# metadata/footer bytes appended to some strokes and must be discarded.
_MAX_DELTA: int = 10_000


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

    # Find recognition section to bound the stroke data region.
    recog_start = data.find(_RECOG_MARKER, 213)
    if recog_start < 0:
        recog_start = len(data)

    strokes: list[Stroke] = []

    # First stroke: anchor and sample count are in the per-page metadata block.
    ax = struct.unpack_from("<f", data, 189)[0]
    ay = struct.unpack_from("<f", data, 193)[0]
    n = struct.unpack_from("<H", data, 203)[0]
    cursor = 213

    if n > 0 and not (math.isnan(ax) or math.isnan(ay)):
        data_end = cursor + n * 5
        if data_end <= recog_start:
            s0 = _decode_freedraw(data, cursor, n, ax, ay)
            # Reject if any point is implausibly far off-page (corrupted metadata).
            if s0.points and all(-20 <= p.x <= 300 and -20 <= p.y <= 300 for p in s0.points):
                strokes.append(s0)
    cursor += n * 5

    # Remaining strokes: scan forward for compact 30-byte headers identified
    # by the 0x490c magic at header offset +16. This handles chain breaks,
    # separator bytes, and non-standard header variants by skipping past them.
    pos = cursor
    while pos + 30 <= recog_start:
        magic_idx = data.find(_HDR_MAGIC, pos + 16)
        if magic_idx < 0:
            break
        hdr = magic_idx - 16
        if hdr < pos:
            pos = magic_idx + 1
            continue
        ax2 = struct.unpack_from("<f", data, hdr + 6)[0]
        ay2 = struct.unpack_from("<f", data, hdr + 10)[0]
        n2 = struct.unpack_from("<H", data, hdr + 20)[0]
        data_end = hdr + 30 + n2 * 5
        if (
            not (math.isnan(ax2) or math.isnan(ay2))
            and -5 <= ax2 <= 165
            and -5 <= ay2 <= 215
            and (abs(ax2) > 0.5 or abs(ay2) > 0.5)
            and 1 <= n2 <= 10000
            and data_end <= recog_start
        ):
            candidate = _decode_freedraw(data, hdr + 30, n2, ax2, ay2)
            if candidate.points and all(-20 <= p.x <= 300 and -20 <= p.y <= 300 for p in candidate.points):
                strokes.append(candidate)
                pos = data_end
            else:
                pos = magic_idx + 1
        else:
            pos = magic_idx + 1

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
        # Sample 0 may have a large delta when the anchor is a default (0,0) rather
        # than the real pen-down position; allow it.  For all later samples a large
        # delta signals an appended metadata footer and we stop here.
        if i > 0 and (abs(dx) > _MAX_DELTA or abs(dy) > _MAX_DELTA):
            break
        force = data[f_base + i]
        cx += dx * _DELTA_SCALE
        cy += dy * _DELTA_SCALE
        points.append(Point(cx, cy, force))

    return Stroke(points)
