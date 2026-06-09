"""Internal document model: Document → Page → Stroke → Point."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Point:
    x: float  # mm from left edge of page
    y: float  # mm from top edge of page
    force: int = 0  # 0-255 pen pressure


@dataclass
class Stroke:
    points: list[Point] = field(default_factory=list)
    # Per-stroke style from recognition section labels (e.g. "ballpoint-1-0")
    color: tuple[int, int, int, int] = (0, 0, 0, 255)  # RGBA 0-255
    width_mm: float = 0.4  # stroke width in mm
    tool: str = "ballpoint"  # tool type from label


@dataclass
class Page:
    page_id: str
    strokes: list[Stroke] = field(default_factory=list)


@dataclass
class DeviceGeometry:
    width_px: int
    height_px: int
    dpi_x: int
    dpi_y: int

    @property
    def width_mm(self) -> float:
        return self.width_px / self.dpi_x * 25.4

    @property
    def height_mm(self) -> float:
        return self.height_px / self.dpi_y * 25.4


@dataclass
class Document:
    path: str
    geometry: DeviceGeometry
    pages: list[Page] = field(default_factory=list)
