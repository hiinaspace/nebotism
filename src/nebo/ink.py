"""Decode BINK binary ink files into Stroke/Point objects."""

from __future__ import annotations

import math
import re
import struct
from collections import Counter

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

# Anchored form used to recognise a *style* label as a whole entry name.
_STYLE_NAME_RE = re.compile(rb"^[a-z]+(?:-[a-z]+)*-\d+-\d+$")

# Pen widths in mm (indices 0–4, Extra Fine → Extra Bold), measured from device GT
# exports (scale 20.34 px/mm) of per-tool width sweeps (5 isolated strokes each).
# Brush is pressure-modulated: its values are the width at *normal* drawing force
# (~76/255); the renderer scales by force/_FORCE_REF (see render/png.py).
_BALLPOINT_WIDTHS: list[float] = [0.3, 0.5, 0.7, 0.85, 1.3]
_BRUSH_WIDTHS: list[float] = [0.20, 0.39, 0.54, 0.74, 0.93]
_HIGHLIGHTER_WIDTHS: list[float] = [1.8, 2.8, 4.5, 5.2, 6.5]
_CALLIGRAPHIC_WIDTHS: list[float] = [0.25, 0.49, 0.74, 1.03, 1.28]
_FOUNTAIN_WIDTHS: list[float] = [0.15, 0.25, 0.34, 0.44, 0.59]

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


def _ascii_name_at(section: bytes, start: int, window: int = 28) -> str:
    """Return the length-prefixed ASCII entry name near `start`, or '' if none."""
    end = min(start + window, len(section) - 4)
    for j in range(start, end):
        ln = struct.unpack_from("<I", section, j)[0]
        if 3 <= ln <= 20 and j + 4 + ln <= len(section):
            cand = section[j + 4 : j + 4 + ln]
            if all(32 <= c < 127 for c in cand):
                return cand.decode("ascii")
    return ""


def _iter_recog_entries(section: bytes):
    """Tokenize the recognition section's uniform entry stream.

    Grammar (little-endian throughout)::

        entry  := count:u32  tuple{count}  body
        tuple  := 16 bytes; the common form is (3:u32, first:u32, 05 ff, ref:u16,
                  last:u32) — a node-id RANGE [first..last] with `ref` a checksum
                  of the range's last stroke (its point_count - 1, +3 for type-B
                  strokes whose 3 trailing pen-up samples we truncate).  Rare
                  variant tuples use other type/ref tags but keep first/last at
                  the same offsets.
        body   := 0:u32 id2:u32 id3:u32 0:u32 namelen:u32 name      (named entry)
                | jsonlen:u32 json                                  (JSON payload)

    The 23-byte ``active-pen-input`` "marker" is itself just an entry whose name
    is ``active-pen-input``; the stream is uniform across the whole section.
    Yields ``(ranges, name)`` where ranges is a list of ``(first, last, ref)``
    (ref is None for variant tuples).  Resyncs byte-by-byte on malformed data.
    """
    o = 0
    end = len(section)
    while o + 24 <= end:
        cnt = struct.unpack_from("<I", section, o)[0]
        if 1 <= cnt <= 4096 and o + 4 + cnt * 16 + 4 <= end:
            ranges: list[tuple[int, int, int | None]] = []
            p = o + 4
            ok = True
            for t in range(cnt):
                typ, first = struct.unpack_from("<II", section, p)
                last = struct.unpack_from("<I", section, p + 12)[0]
                if typ == 3 and section[p + 8 : p + 10] == b"\x05\xff":
                    ref: int | None = struct.unpack_from("<H", section, p + 10)[0]
                elif t > 0 and first <= last < 1 << 24:
                    # Variant tuple (different type/ref tags, same id layout).
                    # Only allowed mid-entry: the first tuple must be canonical
                    # or we would misparse arbitrary data as an entry.
                    ref = None
                else:
                    ok = False
                    break
                if first > last:
                    ok = False
                    break
                ranges.append((first, last, ref))
                p += 16
            if ok and p + 4 <= end:
                nxt = struct.unpack_from("<I", section, p)[0]
                if nxt == 0 and p + 20 <= end:
                    z2, nl = struct.unpack_from("<II", section, p + 12)
                    if z2 == 0 and 0 < nl < 200 and p + 20 + nl <= end:
                        name = section[p + 20 : p + 20 + nl]
                        if all(32 <= c < 127 for c in name):
                            yield ranges, name
                            o = p + 20 + nl
                            continue
                elif 0 < nxt < 1 << 20 and p + 4 + nxt <= end:
                    # JSON payload entry; not a style label, skip its body.
                    o = p + 4 + nxt
                    continue
        o += 1


def _parse_style_partition(
    strokes: list[Stroke], data: bytes, recog_start: int
) -> dict[int, tuple[str, int, int]] | None:
    """Recover the exact per-stroke style map from the recognition section.

    Every pen style used on a page gets one entry named ``<tool>-<w>-<c>`` whose
    tuples list the style's strokes as *node-id ranges*.  Node ids enumerate the
    page's recognition-tree nodes; stroke leaves get consecutive ids in draw
    order, but interleaved non-stroke nodes leave gaps and the base offset varies
    per page.  The mapping that works on every ground-truth capture (black/gray/
    black 3-stroke, 3x3 style grid, alternating words, 220-stroke slide): the
    union of all style ranges is exactly the stroke ids — sort them and the k-th
    smallest id is the k-th decoded stroke.

    Each canonical tuple carries a checksum: ``ref`` equals the range's last
    stroke's ``point_count - 1`` (+3 for type-B strokes, whose 3 trailing pen-up
    samples the device counts but we truncate).  We require the union to cover
    every decoded stroke exactly and most checksums to agree, otherwise return
    ``None`` so the caller can fall back.
    """
    n = len(strokes)
    pcm = [len(s.points) - 1 for s in strokes]

    by_style: dict[tuple[str, int, int], list[tuple[int, int, int | None]]] = {}
    for ranges, name in _iter_recog_entries(data[recog_start:]):
        if not _STYLE_NAME_RE.match(name):
            continue
        m = _LABEL_RE.match(name)
        if m is None:
            continue
        style = (m.group(1).decode("ascii"), int(m.group(2)), int(m.group(3)))
        seen = by_style.setdefault(style, [])
        for r in ranges:
            if r not in seen:
                seen.append(r)

    if not by_style:
        return None

    ids: set[int] = set()
    for ranges in by_style.values():
        for first, last, _ in ranges:
            ids.update(range(first, last + 1))
    if len(ids) != n:
        return None
    idx_of = {node_id: k for k, node_id in enumerate(sorted(ids))}

    assigned: dict[int, tuple[str, int, int]] = {}
    checks = hits = 0
    for style, ranges in by_style.items():
        for first, last, ref in ranges:
            for node_id in range(first, last + 1):
                k = idx_of[node_id]
                if assigned.get(k, style) != style:
                    return None  # two styles claim one stroke: misparse
                assigned[k] = style
            if ref is not None:
                checks += 1
                if 0 <= ref - pcm[idx_of[last]] <= 6:
                    hits += 1

    if checks and hits * 2 < checks:
        return None
    return assigned


def _vote_partition(
    strokes: list[Stroke], data: bytes, recog_start: int
) -> dict[int, tuple[str, int, int]]:
    """Best-effort per-stroke style votes (lenient cousin of the exact parser).

    Unlike :func:`_parse_style_partition` this does not require a complete
    permutation: each style marker's ``05 ff`` records vote for the strokes they
    reference (``id == point_count - 1``, B disambiguates count collisions) and
    each stroke takes its most-voted style.  Used on handwriting pages — where the
    full partition is buried in the recognition tree — to recover at least the
    *highlighter* strokes (which would otherwise be painted as black pen).
    """
    point_counts = [len(s.points) for s in strokes]
    id_to_idx: dict[int, list[int]] = {}
    for i, c in enumerate(point_counts):
        id_to_idx.setdefault(c - 1, []).append(i)

    section = data[recog_start:]
    marker_offsets = [m.start() for m in re.finditer(re.escape(_RECOG_MARKER), section)]
    bounds = marker_offsets + [len(section)]

    votes: dict[int, Counter[tuple[str, int, int]]] = {}
    for k, start in enumerate(marker_offsets):
        seg = section[start + len(_RECOG_MARKER) : bounds[k + 1]]
        records: list[tuple[int, int, str]] = []
        o = 0
        while o < len(seg) - 4:
            if seg[o : o + 2] == b"\x05\xff" and o >= 12:
                ref_id = struct.unpack_from("<H", seg, o + 2)[0]
                _a, _t, b = struct.unpack_from("<III", seg, o - 12)
                records.append((ref_id, b, _ascii_name_at(seg, o)))
                o += 4
            else:
                o += 1

        style = next((n for _, _, n in records if _STYLE_NAME_RE.match(n.encode())), None)
        if style is None:
            continue
        m = _LABEL_RE.match(style.encode())
        if m is None:
            continue
        parsed = (m.group(1).decode("ascii"), int(m.group(2)), int(m.group(3)))
        for ref_id, b, _name in records:
            cands = id_to_idx.get(ref_id)
            if not cands:
                continue
            idx = b if b in cands else cands[0]
            votes.setdefault(idx, Counter())[parsed] += 1

    return {i: c.most_common(1)[0][0] for i, c in votes.items()}


def _apply_recog_labels(strokes: list[Stroke], data: bytes, recog_start: int) -> None:
    """Parse per-stroke style labels from the recognition section and apply to strokes.

    Primary path: the exact node-id-range partition from the style entries (see
    :func:`_parse_style_partition`).  Fallbacks, in order: 1:1 positional mapping
    when #labels == #strokes (simple pages, one pen session per stroke), then a
    dominant style with voted highlighter overrides.
    """
    section = data[recog_start:]
    stroke_styles: list[tuple[str, int, int]] = []
    for m in _LABEL_RE.finditer(section):
        tool = m.group(1).decode("ascii")
        stroke_styles.append((tool, int(m.group(2)), int(m.group(3))))

    if not stroke_styles:
        return

    # Exact per-stroke partition recovered from the style entries' node-id ranges.
    partition = _parse_style_partition(strokes, data, recog_start)
    if partition is not None:
        for i, stroke in enumerate(strokes):
            tool, w_idx, c_idx = partition[i]
            stroke.tool = tool
            stroke.width_mm, stroke.color = _style_from_label(tool, w_idx, c_idx)
        return

    if len(stroke_styles) == len(strokes):
        # One pen session per stroke: 1:1 positional mapping is exact.
        for stroke, (tool, w_idx, c_idx) in zip(strokes, stroke_styles, strict=True):
            stroke.tool = tool
            stroke.width_mm, stroke.color = _style_from_label(tool, w_idx, c_idx)
        return

    # Handwriting pages: assign the dominant style to all strokes, but override
    # with voted *highlighter* strokes (recovered from the markers) so the wide
    # marker swaths don't render as black pen.  Brush sub-shades are left at the
    # dominant style — voting them risks lightening black body text.
    dominant = _dominant_style(stroke_styles)
    votes = _vote_partition(strokes, data, recog_start)
    for i, stroke in enumerate(strokes):
        voted = votes.get(i)
        tool, w_idx, c_idx = voted if (voted and voted[0] == "highlighter") else dominant
        stroke.tool = tool
        stroke.width_mm, stroke.color = _style_from_label(tool, w_idx, c_idx)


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
        if _early_header_at_187(data, recog_start):
            # Compact header overlapping the metadata block (magic at byte 203):
            # the anchor/N fields above are aliased garbage — e.g. N reads the
            # magic itself as 0x0c49 = 3145, which passes plausibility checks and
            # would skip 15 KB of real strokes.  Let the magic scan decode it.
            cursor = 177
        elif (
            n > 0
            and not (math.isnan(ax) or math.isnan(ay))
            and (abs(ax) > 0.5 or abs(ay) > 0.5)
            and cursor + n * 5 <= recog_start
        ):
            s0 = _decode_freedraw(data, cursor, n, ax, ay)
            # Reject if any point is implausibly far off-page (corrupted metadata).
            if s0.points and all(-20 <= p.x <= 300 and -20 <= p.y <= 300 for p in s0.points):
                strokes.append(s0)
            cursor += n * 5
        else:
            # Metadata-layout first stroke is absent/garbage (NaN anchor, an n that
            # overruns the stroke region, or a ~zero anchor — real strokes never
            # start at the exact page origin).  Some captures instead place a
            # compact 0x490c header *inside* the metadata block (header start as
            # early as byte 187), so begin the magic scan just after the
            # stroke-count field rather than at 213.
            cursor = 177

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


def _early_header_at_187(data: bytes, recog_start: int) -> bool:
    """Detect the early-header layout: a compact type-B header at byte 187.

    Such headers put the 0x490c magic exactly at byte 203 (= 187 + 16), aliasing
    the metadata block's anchor/N fields.  Validate the header's own fields before
    trusting it so a metadata-layout page whose N field happens to read 0x0c49 is
    not misclassified.
    """
    if data[203:205] != _HDR_MAGIC:
        return False
    ax = struct.unpack_from("<f", data, 193)[0]
    ay = struct.unpack_from("<f", data, 197)[0]
    n = struct.unpack_from("<H", data, 207)[0]
    return (
        not (math.isnan(ax) or math.isnan(ay))
        and -5 <= ax <= 165
        and -5 <= ay <= 215
        and (abs(ax) > 0.5 or abs(ay) > 0.5)
        and 1 <= n <= 10000
        and 187 + 30 + n * 5 <= recog_start
    )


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
    """Decode one type-F stroke: n absolute float32 XY pairs, then a trailer whose
    first n float32 are per-point pressure (0..1).

    The pressure trailer is what type-B encodes inline as the u8 force channel;
    a normal drawing press reads ~0.30 (≈ type-B force 78/255).  We rescale it to
    the same 0–255 force units so the renderer's pressure model is uniform.  Pages
    with no pressure (e.g. trolleytest) store 0.0 here → force 0, which is correct.
    """
    points: list[Point] = []
    pressure_base = offset + n * 8
    has_pressure = pressure_base + n * 4 <= len(data)
    for i in range(n):
        x = struct.unpack_from("<f", data, offset + i * 8)[0]
        y = struct.unpack_from("<f", data, offset + i * 8 + 4)[0]
        if math.isnan(x) or math.isnan(y):
            break
        force = 0
        if has_pressure:
            pr = struct.unpack_from("<f", data, pressure_base + i * 4)[0]
            if 0.0 <= pr <= 1.0:
                force = round(pr * 255)
        points.append(Point(x, y, force))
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

    # The big-delta cut above can leave 1-3 metadata-footer samples that happen
    # to decode as small deltas, hooking the stroke end sideways.  Signature: the
    # trailing pen-up run (>= 2 samples at force 0) followed by a sample at force
    # >= 128 — a press never resumes after lift-off, so these are footer bytes.
    z = len(points) - 1
    while z >= 0 and points[z].force != 0:
        z -= 1
    tail = len(points) - 1 - z
    if 1 <= tail <= 3 and z >= 1 and points[z - 1].force == 0 and points[z + 1].force >= 128:
        del points[z + 1 :]

    return Stroke(points)
