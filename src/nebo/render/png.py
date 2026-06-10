"""Render a Document page to a PIL RGBA Image.

Rendering strategy:
  - ballpoint / fountain: round stamp chain, solid, with geometric end-taper.
  - brush: round stamp chain with per-point, force-modulated width.
  - highlighter: tilted ellipse stamps at 45° (NE-SW).
  - calligraphic: tilted ellipse stamps at 45° (NE-SW).
"""

from __future__ import annotations

import math
from typing import NamedTuple

from PIL import Image, ImageDraw

from nebo.model import DeviceGeometry, Page, Stroke

# GT-scale for Kobo Sage pages (2480×3307 px for 121.92×162.56 mm page).
GT_PX_PER_MM: float = 2480 / (1440 / 300 * 25.4)  # ≈ 20.34


class _StampKey(NamedTuple):
    tool: str
    width_mm: float
    color: tuple[int, int, int, int]


def _make_ellipse_stamp(
    a_px: float,
    b_px: float,
    angle_deg: float,
    color: tuple[int, int, int, int],
    oversample: int = 4,
) -> Image.Image:
    a_os = max(2, int(math.ceil(a_px * oversample)))
    b_os = max(2, int(math.ceil(b_px * oversample)))
    size_os = (max(a_os, b_os) + 2) * 2
    if size_os % 2:
        size_os += 1
    img = Image.new("RGBA", (size_os, size_os), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    cx = cy = size_os // 2
    draw.ellipse([cx - a_os, cy - b_os, cx + a_os, cy + b_os], fill=color)
    img = img.rotate(angle_deg, resample=Image.Resampling.BICUBIC, expand=False)
    final = size_os // oversample
    if final < 2:
        final = 2
    return img.resize((final, final), Image.Resampling.LANCZOS)


def _make_round_stamp(
    diameter_px: float,
    color: tuple[int, int, int, int],
    oversample: int = 4,
) -> Image.Image:
    d = max(2, int(round(diameter_px)))
    d_os = d * oversample
    img = Image.new("RGBA", (d_os, d_os), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse([0, 0, d_os - 1, d_os - 1], fill=color)
    return img.resize((d, d), Image.Resampling.LANCZOS)


def _build_stamp(key: _StampKey, px_per_mm: float) -> tuple[Image.Image, float]:
    tool, width_mm, color = key
    w_px = width_mm * px_per_mm
    if tool == "highlighter":
        a_px = w_px * 0.72
        b_px = w_px * 0.36
        stamp = _make_ellipse_stamp(a_px, b_px, 45.0, color)
        step_px = max(1.0, b_px * 0.5)
    elif tool == "calligraphic":
        a_px = w_px * 0.70
        b_px = w_px * 0.28
        stamp = _make_ellipse_stamp(a_px, b_px, 45.0, color)
        step_px = max(1.0, b_px * 0.5)
    else:
        stamp = _make_round_stamp(w_px, color)
        step_px = max(1.0, w_px * 0.4)
    return stamp, step_px


def _paste_at(canvas: Image.Image, stamp: Image.Image, x: float, y: float) -> None:
    sw, sh = stamp.size
    px = int(round(x)) - sw // 2
    py = int(round(y)) - sh // 2
    canvas.paste(stamp, (px, py), mask=stamp)


# --- Pressure model (brush) ------------------------------------------------
# Tools whose stroke width is modulated by per-point pen force.
_PRESSURE_TOOLS = frozenset({"brush"})

# Brush is pressure-modulated.  A pressure-sweep capture (one stroke pressed
# light→hard, GT-measured thickness vs the per-point pressure) shows width is
# linear in pressure through the origin: thickness ≈ nominal × force / _FORCE_REF,
# where _FORCE_REF ≈ 76 (255 × 0.30) is the normal drawing force at which the
# rendered width equals the GT-measured nominal (_BRUSH_WIDTHS).  Verified across
# the range: force 255 → 3.3× nominal (2.95 mm vs 0.88 mm at normal), force 127 →
# 1.7×.  frac = clamp(force / _FORCE_REF, _MIN_FRAC, _MAX_FRAC).  The floor keeps
# hover samples (force 0) as thin connectors; the ceiling admits full hard presses.
_FORCE_REF: float = 76.0
_MIN_FRAC: float = 0.12
_MAX_FRAC: float = 3.4

# Quantize per-point stamp diameters to this many px when caching stamps, so a
# pressure stroke reuses a handful of stamp images instead of one per point.
_DIAM_QUANT_PX: float = 1.0

# A smoothed force below this is pen-up / hover, not a press.
_PEN_DOWN_MIN: int = 8

# GT brush strokes sharpen to a point at pen-lift: the ink tapers to ~0 along
# the trailing force-0 pen-up samples, which trace the lift-off path.  Big fast
# strokes carry a long pen-up tail (long taper); cramped handwriting a short
# one (blunt end) — so the taper length is the tail's own arc, not a constant.


def _pressure_frac(force: int) -> float:
    frac = force / _FORCE_REF
    if frac < _MIN_FRAC:
        return _MIN_FRAC
    if frac > _MAX_FRAC:
        return _MAX_FRAC
    return frac


def _quantized_round_stamp(
    diam_px: float,
    color: tuple[int, int, int, int],
    cache: dict[tuple[int, tuple[int, int, int, int]], Image.Image],
) -> Image.Image:
    key = (max(2, int(round(diam_px / _DIAM_QUANT_PX)) * int(_DIAM_QUANT_PX)), color)
    stamp = cache.get(key)
    if stamp is None:
        stamp = _make_round_stamp(float(key[0]), color)
        cache[key] = stamp
    return stamp


def _render_pressure_stroke(
    canvas: Image.Image,
    stroke: Stroke,
    nominal_w_mm: float,
    color: tuple[int, int, int, int],
    px_per_mm: float,
    cache: dict[tuple[int, tuple[int, int, int, int]], Image.Image],
) -> None:
    """Render a brush stroke with per-point, force-modulated stamp width."""
    pts = stroke.points
    if not pts:
        return

    arc = [0.0]
    for i in range(1, len(pts)):
        arc.append(arc[-1] + math.hypot(pts[i].x - pts[i - 1].x, pts[i].y - pts[i - 1].y))
    total = arc[-1]

    # Pen-up tail: the trailing run of samples that are not plausible presses —
    # force ~0 (hover) or exactly 255 (lift-off artifact; a *real* hard press
    # decays through intermediate values instead, e.g. 251, 219, 192 in the
    # pressure sweep).  The device tapers the ink to a point along this run.
    raw = [p.force for p in pts]
    k = len(raw) - 1
    while k >= 0 and (raw[k] < _PEN_DOWN_MIN or raw[k] == 255):
        k -= 1

    if k < 0:
        # No press at all: such strokes still ink at full width on the device
        # (GT: an all-force-0 stroke renders identically to its neighbours), so
        # force 0 means "no pressure data", not "thin".
        raw = [int(_FORCE_REF)] * len(raw)
        tail_start = total
    else:
        # Hold the last pressed width through the tail and taper it to a point
        # along the tail's path, instead of dropping to a _MIN_FRAC whisker.
        for i in range(k + 1, len(raw)):
            raw[i] = raw[k]
        tail_start = arc[k]

    # Median-smooth the force channel: real presses are sustained, but isolated
    # mid-stroke force spikes would otherwise bloom into blobs at the
    # (deliberately high) pressure ceiling.
    forces = [
        sorted(raw[max(0, i - 3) : i + 4])[(min(len(raw), i + 4) - max(0, i - 3)) // 2]
        for i in range(len(raw))
    ]

    def w_px(i: int) -> float:
        w = nominal_w_mm * _pressure_frac(forces[i]) * px_per_mm
        if arc[i] > tail_start and total > tail_start:
            w *= (total - arc[i]) / (total - tail_start)
        return w

    def stamp_at(xm: float, ym: float, d_px: float) -> None:
        stamp = _quantized_round_stamp(d_px, color, cache)
        _paste_at(canvas, stamp, xm * px_per_mm, ym * px_per_mm)

    stamp_at(pts[0].x, pts[0].y, w_px(0))
    for i in range(1, len(pts)):
        p0, p1 = pts[i - 1], pts[i]
        dx = (p1.x - p0.x) * px_per_mm
        dy = (p1.y - p0.y) * px_per_mm
        dist = math.hypot(dx, dy)
        w0, w1 = w_px(i - 1), w_px(i)
        step = max(1.0, min(w0, w1) * 0.4)
        n = max(1, int(math.ceil(dist / step)))
        for j in range(1, n + 1):
            t = j / n
            stamp_at(
                p0.x + t * (p1.x - p0.x),
                p0.y + t * (p1.y - p0.y),
                w0 + t * (w1 - w0),
            )


def _render_stamp_stroke(
    canvas: Image.Image,
    stroke: Stroke,
    stamp: Image.Image,
    step_px: float,
    px_per_mm: float,
) -> None:
    if not stroke.points:
        return

    def stamp_mm(xm: float, ym: float) -> None:
        _paste_at(canvas, stamp, xm * px_per_mm, ym * px_per_mm)

    stamp_mm(stroke.points[0].x, stroke.points[0].y)
    for i in range(1, len(stroke.points)):
        p0, p1 = stroke.points[i - 1], stroke.points[i]
        dx = (p1.x - p0.x) * px_per_mm
        dy = (p1.y - p0.y) * px_per_mm
        dist = math.hypot(dx, dy)
        n = max(1, int(math.ceil(dist / step_px)))
        for j in range(1, n + 1):
            t = j / n
            stamp_mm(p0.x + t * (p1.x - p0.x), p0.y + t * (p1.y - p0.y))


_LINE_TOOLS = frozenset({"ballpoint", "fountain"})

# Geometric end-taper for line tools.  Device strokers thin the ink toward
# stroke ends (pen lift-off) even when the force channel is flat 0 (as in
# trolleytest).  Width ramps from _TAPER_END_FRAC at each tip up to full over
# _TAPER_LEN_MM of path length.
_TAPER_LEN_MM: float = 1.0
_TAPER_END_FRAC: float = 0.25

# A stroke whose whole path is shorter than this is a tap/dot, not a stroke: the
# device renders these as fat blobs.  Without this they'd be tapered down to a
# faint speck (the taper shrinks both ends of a short stroke to nothing).
_TAP_MAX_MM: float = 1.2
_TAP_SCALE: float = 1.6


def _render_tapered_line_stroke(
    canvas: Image.Image,
    stroke: Stroke,
    color: tuple[int, int, int, int],
    width_px: float,
    px_per_mm: float,
    cache: dict[tuple[int, tuple[int, int, int, int]], Image.Image],
) -> None:
    """Render a line-tool stroke as a stamp chain that tapers at both ends."""
    coords = [(p.x * px_per_mm, p.y * px_per_mm) for p in stroke.points]
    if not coords:
        return

    arc = [0.0]
    for i in range(1, len(coords)):
        arc.append(
            arc[-1] + math.hypot(coords[i][0] - coords[i - 1][0], coords[i][1] - coords[i - 1][1])
        )
    total = arc[-1]

    # Tap / dot: render one fat blob at the centroid instead of a tapered speck.
    if total < _TAP_MAX_MM * px_per_mm:
        cx = sum(x for x, _ in coords) / len(coords)
        cy = sum(y for _, y in coords) / len(coords)
        _paste_at(canvas, _quantized_round_stamp(width_px * _TAP_SCALE, color, cache), cx, cy)
        return

    taper_px = _TAPER_LEN_MM * px_per_mm

    def w_at(s: float) -> float:
        if taper_px <= 0 or total <= 0:
            return width_px
        f = min(s, total - s) / taper_px
        return width_px * max(_TAPER_END_FRAC, min(1.0, f))

    def stamp(x: float, y: float, d: float) -> None:
        _paste_at(canvas, _quantized_round_stamp(d, color, cache), x, y)

    stamp(coords[0][0], coords[0][1], w_at(0.0))
    for i in range(1, len(coords)):
        (x0, y0), (x1, y1) = coords[i - 1], coords[i]
        seg = math.hypot(x1 - x0, y1 - y0)
        step = max(1.0, min(w_at(arc[i - 1]), w_at(arc[i])) * 0.35)
        n = max(1, int(math.ceil(seg / step)))
        for j in range(1, n + 1):
            t = j / n
            stamp(x0 + t * (x1 - x0), y0 + t * (y1 - y0), w_at(arc[i - 1] + t * seg))


def page_to_png(
    page: Page,
    geometry: DeviceGeometry,
    px_per_mm: float = GT_PX_PER_MM,
) -> Image.Image:
    """Render one page to an RGB PIL Image.

    Default px_per_mm matches the GT PNG export resolution (~20.34 px/mm = ~517 dpi).
    Use px_per_mm = geometry.dpi_x / 25.4 to render at device DPI (e.g. 300 dpi).
    """
    w = int(round(geometry.width_mm * px_per_mm))
    h = int(round(geometry.height_mm * px_per_mm))
    canvas = Image.new("RGBA", (w, h), (255, 255, 255, 255))

    stamp_cache: dict[_StampKey, tuple[Image.Image, float]] = {}
    pressure_cache: dict[tuple[int, tuple[int, int, int, int]], Image.Image] = {}

    def render_stroke(target: Image.Image, stroke: Stroke) -> None:
        color = stroke.color
        w_px = stroke.width_mm * px_per_mm
        if stroke.tool in _LINE_TOOLS:
            _render_tapered_line_stroke(target, stroke, color, w_px, px_per_mm, pressure_cache)
        elif stroke.tool in _PRESSURE_TOOLS:
            _render_pressure_stroke(
                target, stroke, stroke.width_mm, color, px_per_mm, pressure_cache
            )
        else:
            key = _StampKey(stroke.tool, stroke.width_mm, color)
            if key not in stamp_cache:
                stamp_cache[key] = _build_stamp(key, px_per_mm)
            stamp, step_px = stamp_cache[key]
            _render_stamp_stroke(target, stroke, stamp, step_px, px_per_mm)

    # Highlighter is drawn first so it sits *behind* the ink (the device's marker
    # underlays the text).  It is opaque at its palette colour — GT measurements
    # show the swath is a solid gray-134, not a lightened/translucent wash — with
    # the black ink legible on top.
    strokes = [s for s in page.strokes if s.points]
    for stroke in strokes:
        if stroke.tool == "highlighter":
            render_stroke(canvas, stroke)
    for stroke in strokes:
        if stroke.tool != "highlighter":
            render_stroke(canvas, stroke)

    return canvas.convert("RGB")
