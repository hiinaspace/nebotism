"""Render a Document page to SVG."""

from __future__ import annotations

import xml.etree.ElementTree as ET

from nebo.model import DeviceGeometry, Page, Stroke

_SVG_NS = "http://www.w3.org/2000/svg"


def _stroke_css(stroke: Stroke) -> dict[str, str]:
    """Return SVG presentation attributes for a stroke."""
    r, g, b, a = stroke.color
    color_hex = f"#{r:02x}{g:02x}{b:02x}"
    attrs: dict[str, str] = {
        "stroke": color_hex,
        "stroke-width": f"{stroke.width_mm:.4f}",
        "stroke-linecap": "round",
        "stroke-linejoin": "round",
    }
    if a < 255:
        attrs["stroke-opacity"] = f"{a / 255:.4f}"
    return attrs


def page_to_svg(page: Page, geometry: DeviceGeometry, rotate: int = 0) -> str:
    """Return an SVG string for one page, coordinates in mm.

    ``rotate`` turns the rendered page clockwise by 0/90/180/270 degrees
    (for notebooks written with the device held in landscape).
    """
    if rotate not in (0, 90, 180, 270):
        raise ValueError(f"rotate must be 0, 90, 180 or 270, got {rotate}")
    pw, ph = geometry.width_mm, geometry.height_mm
    out_w, out_h = (ph, pw) if rotate in (90, 270) else (pw, ph)

    root = ET.Element(
        "svg",
        xmlns=_SVG_NS,
        width=f"{out_w:.4f}mm",
        height=f"{out_h:.4f}mm",
        viewBox=f"0 0 {out_w:.4f} {out_h:.4f}",
    )

    # White background
    ET.SubElement(
        root,
        "rect",
        x="0",
        y="0",
        width=str(out_w),
        height=str(out_h),
        fill="white",
    )

    parent = root
    if rotate:
        transform = {
            90: f"translate({ph:.4f} 0) rotate(90)",
            180: f"translate({pw:.4f} {ph:.4f}) rotate(180)",
            270: f"translate(0 {pw:.4f}) rotate(-90)",
        }[rotate]
        parent = ET.SubElement(root, "g", transform=transform)

    # Highlighter first so it sits behind the ink, as on the device (it is
    # opaque at its palette gray, not translucent).
    ordered = [s for s in page.strokes if s.tool == "highlighter"] + [
        s for s in page.strokes if s.tool != "highlighter"
    ]
    for stroke in ordered:
        if len(stroke.points) < 2:
            # Single-point stroke: render as a small circle.
            if stroke.points:
                p = stroke.points[0]
                r, g, b, _ = stroke.color
                ET.SubElement(
                    parent,
                    "circle",
                    cx=f"{p.x:.4f}",
                    cy=f"{p.y:.4f}",
                    r=f"{stroke.width_mm / 2:.4f}",
                    fill=f"#{r:02x}{g:02x}{b:02x}",
                )
            continue

        d_parts = [f"M {stroke.points[0].x:.4f},{stroke.points[0].y:.4f}"]
        for pt in stroke.points[1:]:
            d_parts.append(f"L {pt.x:.4f},{pt.y:.4f}")

        ET.SubElement(
            parent,
            "path",
            {"d": " ".join(d_parts), "fill": "none", **_stroke_css(stroke)},
        )

    ET.indent(root, space="  ")
    return ET.tostring(root, encoding="unicode", xml_declaration=False)
