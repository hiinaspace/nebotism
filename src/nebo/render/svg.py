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


def page_to_svg(page: Page, geometry: DeviceGeometry) -> str:
    """Return an SVG string for one page, coordinates in mm."""
    w = f"{geometry.width_mm:.4f}mm"
    h = f"{geometry.height_mm:.4f}mm"
    vb = f"0 0 {geometry.width_mm:.4f} {geometry.height_mm:.4f}"

    root = ET.Element(
        "svg",
        xmlns=_SVG_NS,
        width=w,
        height=h,
        viewBox=vb,
    )

    # White background
    ET.SubElement(
        root,
        "rect",
        x="0",
        y="0",
        width=str(geometry.width_mm),
        height=str(geometry.height_mm),
        fill="white",
    )

    for stroke in page.strokes:
        if len(stroke.points) < 2:
            # Single-point stroke: render as a small circle.
            if stroke.points:
                p = stroke.points[0]
                r, g, b, _ = stroke.color
                ET.SubElement(
                    root,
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
            root,
            "path",
            d=" ".join(d_parts),
            fill="none",
            **_stroke_css(stroke),
        )

    ET.indent(root, space="  ")
    return ET.tostring(root, encoding="unicode", xml_declaration=False)
