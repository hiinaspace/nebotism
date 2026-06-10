"""Tests for the SVG/PNG renderers."""

from __future__ import annotations

from pathlib import Path

import pytest

from nebo.container import load_document
from nebo.render.svg import page_to_svg

SAMPLES = Path(__file__).parent.parent / "samples"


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
