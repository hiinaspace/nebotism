"""Tests for BINK ink decoder."""

from __future__ import annotations

import zipfile
from pathlib import Path

from nebo.ink import decode_ink

SAMPLES = Path(__file__).parent.parent / "samples"


def read_bink(nebo_path: str, page_id: str) -> bytes:
    with zipfile.ZipFile(SAMPLES / nebo_path) as z:
        return z.read(f"pages/{page_id}/ink.bink")


class TestHorizontalLine:
    def test_one_stroke(self):
        strokes = decode_ink(read_bink("one horizontal line.nebo", "vwlajnma"))
        assert len(strokes) == 1

    def test_sample_count(self):
        strokes = decode_ink(read_bink("one horizontal line.nebo", "vwlajnma"))
        assert len(strokes[0].points) == 182

    def test_approximately_horizontal(self):
        strokes = decode_ink(read_bink("one horizontal line.nebo", "vwlajnma"))
        ys = [p.y for p in strokes[0].points]
        assert max(ys) - min(ys) < 5.0, "Y spread should be < 5mm for horizontal line"

    def test_x_range(self):
        strokes = decode_ink(read_bink("one horizontal line.nebo", "vwlajnma"))
        xs = [p.x for p in strokes[0].points]
        assert max(xs) - min(xs) > 30.0, "X span should be > 30mm"

    def test_in_page_bounds(self):
        strokes = decode_ink(read_bink("one horizontal line.nebo", "vwlajnma"))
        for pt in strokes[0].points:
            assert 0 <= pt.x <= 122, f"X out of bounds: {pt.x}"
            assert 0 <= pt.y <= 163, f"Y out of bounds: {pt.y}"


class TestVerticalLine:
    def test_approximately_vertical(self):
        strokes = decode_ink(read_bink("one vertical line.nebo", "somrrhad"))
        assert len(strokes) == 1
        xs = [p.x for p in strokes[0].points]
        assert max(xs) - min(xs) < 5.0, "X spread should be < 5mm for vertical line"

    def test_y_range(self):
        strokes = decode_ink(read_bink("one vertical line.nebo", "somrrhad"))
        ys = [p.y for p in strokes[0].points]
        assert max(ys) - min(ys) > 30.0, "Y span should be > 30mm"


class TestDot:
    def test_one_stroke(self):
        strokes = decode_ink(read_bink("one dot.nebo", "dvwebtwh"))
        assert len(strokes) == 1

    def test_dot_position(self):
        strokes = decode_ink(read_bink("one dot.nebo", "dvwebtwh"))
        pts = strokes[0].points
        xs = [p.x for p in pts]
        ys = [p.y for p in pts]
        # Dot is at approximately (60.6, 82.0)mm
        assert abs(sum(xs) / len(xs) - 60.6) < 1.0
        assert abs(sum(ys) / len(ys) - 82.0) < 1.0

    def test_dot_is_small(self):
        strokes = decode_ink(read_bink("one dot.nebo", "dvwebtwh"))
        pts = strokes[0].points
        xs = [p.x for p in pts]
        ys = [p.y for p in pts]
        assert max(xs) - min(xs) < 2.0, "Dot span should be < 2mm"
        assert max(ys) - min(ys) < 2.0, "Dot span should be < 2mm"


class TestTwoStrokes:
    def test_two_strokes(self):
        strokes = decode_ink(read_bink("two strokes.nebo", "wlkkfvjf"))
        assert len(strokes) == 2

    def test_different_y_positions(self):
        strokes = decode_ink(read_bink("two strokes.nebo", "wlkkfvjf"))
        y1 = sum(p.y for p in strokes[0].points) / len(strokes[0].points)
        y2 = sum(p.y for p in strokes[1].points) / len(strokes[1].points)
        assert abs(y1 - y2) > 50, "Two strokes should be at different Y positions"


class TestBlankPage:
    def test_blank_page_no_strokes(self):
        strokes = decode_ink(read_bink("one horizontal line.nebo", "mkucdyef"))
        assert strokes == []


class TestTypeFPressure:
    """The pressure sweep is a single type-F brush stroke (absolute float32) whose
    per-point pressure lives in the trailer; it must decode as varying force, not 0."""

    def _stroke(self):
        ss = decode_ink(read_bink("pressure sweep.nebo", "wojyjpca"))
        return max(ss, key=lambda s: len(s.points))

    def test_pressure_varies(self):
        forces = [p.force for p in self._stroke().points]
        assert min(forces) > 0, "type-F per-point pressure should not decode as 0"
        assert max(forces) - min(forces) > 100, "light→hard sweep should span a wide force range"


class TestStylePartition:
    """Black/gray/black capture: the black style's marker references the two
    non-contiguous strokes {0, 2}; gray references {1}. Verifies the recognition
    section's per-stroke style partition is recovered exactly (not dominant-style)."""

    def _strokes(self):
        return decode_ink(read_bink("3 stroke aba.nebo", "gdjlzruj"))

    def test_three_strokes(self):
        assert len(self._strokes()) == 3

    def test_outer_strokes_black(self):
        strokes = self._strokes()
        assert strokes[0].color == (0, 0, 0, 255)
        assert strokes[2].color == (0, 0, 0, 255)

    def test_middle_stroke_gray(self):
        strokes = self._strokes()
        assert strokes[1].color == (134, 134, 134, 255)


class TestEarlyHeaderLayout:
    """Some captures place the first stroke's compact 0x490c header *inside* the
    45-byte metadata block (start as early as byte 187), leaving garbage in the
    metadata's anchor/N fields.  These pages used to decode as 0 strokes."""

    def test_9strokes_decodes(self):
        assert len(decode_ink(read_bink("9strokes.nebo", "tbjattph"))) == 9

    def test_words_decodes(self):
        assert len(decode_ink(read_bink("words alternating.nebo", "icbymfxe"))) == 16

    def test_aliased_metadata_n_not_trusted(self):
        """eybivygd has an early header whose magic aliases the metadata N field
        as a *plausible* 3145, which used to skip 15 KB of real strokes (decoded
        132 of 204).  The style-range union pins the true count at 204."""
        assert len(decode_ink(read_bink("effectiveslop.nebo", "eybivygd"))) == 204

    def test_zero_anchor_phantom_stroke_rejected(self):
        """wydyrpmc's metadata reads ax=ay=0, n=1 — a phantom 1-point stroke at
        the page origin that used to break the style partition (181 vs 180)."""
        assert len(decode_ink(read_bink("effectiveslop.nebo", "wydyrpmc"))) == 180


class TestStyleRangePartition:
    """3x3 grid drawn left-to-right top-to-bottom: rows are black brush, light-gray
    brush, highlighter.  The style entries' node-id ranges must map back to draw
    order (k-th smallest covered id = k-th stroke)."""

    def _strokes(self):
        return decode_ink(read_bink("9strokes.nebo", "tbjattph"))

    def test_row1_black_brush(self):
        strokes = self._strokes()
        for s in strokes[0:3]:
            assert (s.tool, s.color) == ("brush", (0, 0, 0, 255))

    def test_row2_gray_brush(self):
        strokes = self._strokes()
        for s in strokes[3:6]:
            assert (s.tool, s.color) == ("brush", (218, 218, 218, 255))

    def test_row3_highlighter(self):
        strokes = self._strokes()
        for s in strokes[6:9]:
            assert s.tool == "highlighter"

    def test_alternating_words(self):
        """black/gray/black words: non-contiguous ranges for the black style."""
        strokes = decode_ink(read_bink("words alternating.nebo", "icbymfxe"))
        blacks = {i for i, s in enumerate(strokes) if s.color == (0, 0, 0, 255)}
        grays = {i for i, s in enumerate(strokes) if s.color == (218, 218, 218, 255)}
        assert blacks == set(range(0, 6)) | set(range(10, 16))
        assert grays == set(range(6, 10))
