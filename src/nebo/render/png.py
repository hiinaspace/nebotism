"""Render a Document page to a PIL RGBA Image.

Brush tips:
  - ballpoint / fountain / brush: round circle, diameter = width_mm
  - highlighter: tilted ellipse at 45° (NE-SW), a = 0.72×width, b = 0.36×width
  - calligraphic: tilted ellipse at 45° (NE-SW), a = 0.70×width, b = 0.28×width

Stamps are cached by (tool, width_mm, color) to avoid re-rendering per stroke.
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
    return img.resize((d, d), Image.LANCZOS)


def _make_ellipse_stamp(
    a_px: float,
    b_px: float,
    angle_deg: float,
    color: tuple[int, int, int, int],
    oversample: int = 4,
) -> Image.Image:
    """Return an RGBA stamp: axis-aligned ellipse with semi-axes a, b, then rotated."""
    a_os = max(2, int(math.ceil(a_px * oversample)))
    b_os = max(2, int(math.ceil(b_px * oversample)))
    # Extra padding so rotation doesn't clip corners.
    size_os = (max(a_os, b_os) + 2) * 2
    if size_os % 2:
        size_os += 1
    img = Image.new("RGBA", (size_os, size_os), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    cx = cy = size_os // 2
    draw.ellipse([cx - a_os, cy - b_os, cx + a_os, cy + b_os], fill=color)
    img = img.rotate(angle_deg, resample=Image.BICUBIC, expand=False)
    final = size_os // oversample
    if final < 2:
        final = 2
    return img.resize((final, final), Image.LANCZOS)


def _build_stamp(key: _StampKey, px_per_mm: float) -> tuple[Image.Image, float]:
    """Return (stamp_image, step_px) for the given style key."""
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


def _render_stroke(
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

    cache: dict[_StampKey, tuple[Image.Image, float]] = {}

    for stroke in page.strokes:
        if not stroke.points:
            continue
        key = _StampKey(stroke.tool, stroke.width_mm, stroke.color)
        if key not in cache:
            cache[key] = _build_stamp(key, px_per_mm)
        stamp, step_px = cache[key]
        _render_stroke(canvas, stroke, stamp, step_px, px_per_mm)

    return canvas.convert("RGB")
