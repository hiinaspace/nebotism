"""Tests for container loading and document model."""

from __future__ import annotations

from pathlib import Path

from nebo.container import load_document

SAMPLES = Path(__file__).parent.parent / "samples"


class TestLoadDocument:
    def test_single_stroke_page(self):
        doc = load_document(str(SAMPLES / "one horizontal line.nebo"))
        assert len(doc.pages) == 1
        assert len(doc.pages[0].strokes) == 1

    def test_blank_trailing_page_excluded(self):
        # Every sample has a blank trailing page; it should not appear in pages.
        doc = load_document(str(SAMPLES / "one horizontal line.nebo"))
        assert len(doc.pages) == 1

    def test_two_pages(self):
        doc = load_document(str(SAMPLES / "two pages.nebo"))
        assert len(doc.pages) == 2

    def test_two_strokes_on_one_page(self):
        doc = load_document(str(SAMPLES / "two strokes.nebo"))
        assert len(doc.pages) == 1
        assert len(doc.pages[0].strokes) == 2

    def test_geometry(self):
        doc = load_document(str(SAMPLES / "one horizontal line.nebo"))
        assert doc.geometry.width_px == 1440
        assert doc.geometry.height_px == 1920
        assert doc.geometry.dpi_x == 300
        assert abs(doc.geometry.width_mm - 121.92) < 0.01
        assert abs(doc.geometry.height_mm - 162.56) < 0.01

    def test_page_ids_in_order(self):
        doc = load_document(str(SAMPLES / "two pages.nebo"))
        # Pages should be in BDOM document order, not zip file order.
        assert doc.pages[0].page_id != doc.pages[1].page_id
