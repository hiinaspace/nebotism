"""Tests for the SVG/PNG renderers."""

from __future__ import annotations

from pathlib import Path

import pytest

from nebo.container import load_document
from nebo.model import Page, Point, Stroke
from nebo.render.svg import page_to_svg

SAMPLES = Path(__file__).parent.parent / "samples"


def test_highlighter_drawn_behind_ink():
    pen = Stroke([Point(0, 0), Point(10, 0)], color=(0, 0, 0, 255), tool="ballpoint")
    marker = Stroke([Point(0, 0), Point(10, 0)], color=(134, 134, 134, 255), tool="highlighter")
    page = Page(page_id="testpage", strokes=[pen, marker])
    doc = load_document(str(SAMPLES / "one horizontal line.nebo"))
    svg = page_to_svg(page, doc.geometry)
    assert svg.index('stroke="#868686"') < svg.index('stroke="#000000"')


class TestSvgRotate:
    def _doc(self):
        return load_document(str(SAMPLES / "one horizontal line.nebo"))

    def test_no_rotate_keeps_portrait_viewbox(self):
        doc = self._doc()
        svg = page_to_svg(doc.pages[0], doc.geometry)
        assert 'viewBox="0 0 121.9200 162.5600"' in svg
        assert "<g" not in svg

    def test_rotate_90_swaps_dimensions_and_transforms(self):
        doc = self._doc()
        svg = page_to_svg(doc.pages[0], doc.geometry, rotate=90)
        assert 'viewBox="0 0 162.5600 121.9200"' in svg
        assert 'transform="translate(162.5600 0) rotate(90)"' in svg

    def test_rotate_180_keeps_dimensions(self):
        doc = self._doc()
        svg = page_to_svg(doc.pages[0], doc.geometry, rotate=180)
        assert 'viewBox="0 0 121.9200 162.5600"' in svg
        assert "rotate(180)" in svg

    def test_rotate_270(self):
        doc = self._doc()
        svg = page_to_svg(doc.pages[0], doc.geometry, rotate=270)
        assert 'viewBox="0 0 162.5600 121.9200"' in svg
        assert 'transform="translate(0 121.9200) rotate(-90)"' in svg

    def test_invalid_rotate_rejected(self):
        doc = self._doc()
        with pytest.raises(ValueError):
            page_to_svg(doc.pages[0], doc.geometry, rotate=45)
