"""Decode BINK binary ink files into Stroke/Point objects."""

from __future__ import annotations

import math
import re
import struct

from nebo.model import Point, Stroke

# mm per int16 delta unit for freedraw strokes
_DELTA_SCALE: float = 0.002

# Magic bytes at offset +16 of every valid compact stroke header.
_HDR_MAGIC = b"\x49\x0c"

# Recognition-section marker (23-byte unique prefix).  The 7-byte core alone
# can appear by coincidence inside stroke force data; the label that immediately
# follows it never does.
_RECOG_MARKER = b"\x00\x00\x00\x10\x00\x00\x00active-pen-input"

# Maximum reasonable delta per sample (10 mm).  Values beyond this appear as
# metadata/footer bytes appended to some strokes and must be discarded.
_MAX_DELTA: int = 10_000

# Regex to match per-stroke style labels in the recognition section.
# Format: <tool>-<width_idx>-<color_idx>, e.g. "ballpoint-1-0", "highlighter-4-2".
_LABEL_RE = re.compile(rb"([a-z]+(?:-[a-z]+)*)-(\d+)-(\d+)")

# Pen widths in mm (indices 0–4, Extra Fine → Extra Bold).
# Measured from device GT exports at 100 DPI (scale 20.34 px/mm).
_BALLPOINT_WIDTHS: list[float] = [0.3, 0.5, 0.7, 0.85, 1.3]
_BRUSH_WIDTHS: list[float] = [0.5, 1.0, 2.0, 4.0, 8.0]
_HIGHLIGHTER_WIDTHS: list[float] = [1.8, 2.8, 4.5, 5.2, 6.5]
_CALLIGRAPHIC_WIDTHS: list[float] = [0.3, 0.6, 1.0, 2.0, 3.5]
_FOUNTAIN_WIDTHS: list[float] = [0.3, 0.5, 0.7, 0.85, 1.3]

# Ink color palette measured from device GT PNG exports (Kobo Sage = grayscale e-ink).
# RGBA, alpha=255 (opaque). Same grayscale shades used by all pen/highlight tools.
_INK_COLORS: list[tuple[int, int, int, int]] = [
    (0, 0, 0, 255),  # 0: Black
    (82, 82, 82, 255),  # 1: Dark gray
    (134, 134, 134, 255),  # 2: Medium gray
    (178, 178, 178, 255),  # 3: Light gray
    (218, 218, 218, 255),  # 4: Very light gray
]


_TOOL_WIDTHS: dict[str, list[float]] = {
    "ballpoint": _BALLPOINT_WIDTHS,
    "brush": _BRUSH_WIDTHS,
    "highlighter": _HIGHLIGHTER_WIDTHS,
    "calligraphic": _CALLIGRAPHIC_WIDTHS,
    "fountain": _FOUNTAIN_WIDTHS,
}


def _style_from_label(
    tool: str, width_idx: int, color_idx: int
) -> tuple[float, tuple[int, int, int, int]]:
    """Return (width_mm, rgba) from a parsed recognition label."""
    widths = _TOOL_WIDTHS.get(tool, _BALLPOINT_WIDTHS)
    w = widths[width_idx] if 0 <= width_idx < len(widths) else widths[-1]
    c = _INK_COLORS[color_idx] if 0 <= color_idx < len(_INK_COLORS) else _INK_COLORS[0]
    return w, c


def _dominant_style(styles: list[tuple[str, int, int]]) -> tuple[str, int, int]:
    """Pick a single dominant style for pages where strokes outnumber labels.

    Ranks by (color index, is-highlighter, width index) and takes the minimum:
    the darkest colour, preferring a non-highlighter tool, ties broken toward the
    thinner width.  This avoids the failure mode where a near-white highlighter
    session (e.g. ``highlighter-4-4`` = colour 218) is chosen and paints the whole
    page invisible, while still rendering visibly on black-dominant pages.
    """
    return min(styles, key=lambda s: (s[2], s[0] == "highlighter", s[1]))


def _apply_recog_labels(strokes: list[Stroke], data: bytes, recog_start: int) -> None:
    """Parse per-stroke style labels from the recognition section and apply to strokes.

    Each ``active-pen-input`` group is one pen session.  Simple pages have one
    session per stroke, so #labels == #strokes and the mapping is 1:1 (correct).

    On complex pages a session spans many strokes and the per-stroke partition is
    NOT recoverable from the recognition section (the reference records overlap
    across groups; stroke headers carry no group tag — see FORMAT.md).  In that
    case we assign a single dominant style (see :func:`_dominant_style`) to every
    stroke.  This is a deliberate heuristic, superseded only once the page.bdom
    stroke→style mapping is reverse-engineered.
    """
    section = data[recog_start:]
    stroke_styles: list[tuple[str, int, int]] = []
    for m in _LABEL_RE.finditer(section):
        tool = m.group(1).decode("ascii")
        stroke_styles.append((tool, int(m.group(2)), int(m.group(3))))

    if not stroke_styles:
        return

    if len(stroke_styles) == len(strokes):
        # One pen session per stroke: 1:1 positional mapping is exact.
        for stroke, (tool, w_idx, c_idx) in zip(strokes, stroke_styles, strict=True):
            stroke.tool = tool
            stroke.width_mm, stroke.color = _style_from_label(tool, w_idx, c_idx)
        return

    tool, w_idx, c_idx = _dominant_style(stroke_styles)
    width_mm, color = _style_from_label(tool, w_idx, c_idx)
    for stroke in strokes:
        stroke.tool = tool
        stroke.width_mm, stroke.color = width_mm, color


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

    # Find recognition section to bound the stroke data region.
    recog_start = data.find(_RECOG_MARKER, 213)
    if recog_start < 0:
        recog_start = len(data)

    strokes: list[Stroke] = []

    if count_or_anchor_y < 100:
        strokes.append(_decode_dot(data))
        # Some pages mix a dot stroke with trailing freedraw compact headers.
        # Continue scanning after the dot data rather than returning early.
        cursor = 197 + count_or_anchor_y * 8
    else:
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

    # Remaining strokes: scan forward for compact headers.  Two header types share
    # the same 0x490c magic marker:
    #
    # Type-B (30-byte, delta-encoded): magic at header+16; ax/ay anchor at +6/+10;
    #   n (u16) at +20; data = n×5 bytes block-layout deltas from anchor.
    #
    # Type-F (20-byte, absolute float32): magic immediately followed by 0x0000,
    #   n (u32) at magic+4, data = n×8 bytes of absolute float32 XY pairs at magic+8.
    #   No anchor; typically appears after chain-break separators or immediately after
    #   a type-B data region (with as few as 6 bytes of prefix before the magic).
    #
    # Search from pos (not pos+16) so type-F headers that appear within 16 bytes of
    # the previous stroke end are not missed.
    pos = cursor
    while pos < recog_start:
        magic_idx = data.find(_HDR_MAGIC, pos)
        if magic_idx < 0 or magic_idx >= recog_start:
            break

        # Try type-B first: header starts at magic_idx - 16.
        hdr = magic_idx - 16
        if hdr >= pos:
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
                if candidate.points and all(
                    -20 <= p.x <= 300 and -20 <= p.y <= 300 for p in candidate.points
                ):
                    strokes.append(candidate)
                    pos = data_end
                    continue

        # Try type-F: absolute float32 XY pairs; n as u32 at magic+4; data at magic+8.
        if magic_idx + 8 < recog_start and data[magic_idx + 2] == 0 and data[magic_idx + 3] == 0:
            n_f = struct.unpack_from("<I", data, magic_idx + 4)[0]
            data_end_f = magic_idx + 8 + n_f * 8
            if 1 <= n_f <= 10000 and data_end_f <= recog_start:
                candidate_f = _decode_abs_float32(data, magic_idx + 8, n_f)
                if candidate_f.points and all(
                    -20 <= p.x <= 300 and -20 <= p.y <= 300 for p in candidate_f.points
                ):
                    strokes.append(candidate_f)
                    pos = data_end_f
                    continue

        pos = magic_idx + 1

    if recog_start < len(data):
        _apply_recog_labels(strokes, data, recog_start)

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


def _decode_abs_float32(data: bytes, offset: int, n: int) -> Stroke:
    """Decode one type-F stroke stored as n absolute float32 XY pairs (no force channel)."""
    points: list[Point] = []
    for i in range(n):
        x = struct.unpack_from("<f", data, offset + i * 8)[0]
        y = struct.unpack_from("<f", data, offset + i * 8 + 4)[0]
        if math.isnan(x) or math.isnan(y):
            break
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
