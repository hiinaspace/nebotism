"""Generate a synthetic .nebo file sweeping known pen styles in a grid.

Produces a 2-page file matching real device structure:
  - Page 1: one short horizontal stroke per tool × width (5×5=25) plus color
    sweep row (5 strokes) = 30 strokes total.
  - Page 2: trailing blank page (as all real device files have one).

All structural scaffolding matches real device files (per-page meta.json,
style.css, content vs blank page.bdom, 2-page index.bdom/rel.json, DEFLATE).

Usage:
    uv run python scripts/gen_nebo.py [output.nebo]
"""

from __future__ import annotations

import io
import json
import random
import string
import struct
import zipfile
from datetime import datetime, timezone
from pathlib import Path

# ---------------------------------------------------------------------------
# Template source: real device sample used for scaffolding blobs
# ---------------------------------------------------------------------------

_TEMPLATE_NEBO = Path(__file__).parent.parent / "samples" / "one horizontal line.nebo"

# Page IDs in the template file (content page + blank trailing page).
_TEMPLATE_CONTENT_PID = "vwlajnma"
_TEMPLATE_BLANK_PID   = "mkucdyef"

# ---------------------------------------------------------------------------
# BINK file header: magic + version + channels + preamble (bytes 0-167).
# ---------------------------------------------------------------------------

_BINK_HEADER = bytes.fromhex(
    "42494e4b000500000000010000000400000001000000582004010001000000020000006d6d"
    "01000000592004010001000000020000006d6d0100000046200401000000000001000000"
    "542002010001000000020000006d734400000004000000000000000000000008000000"
    "200401000400000000000000080000002004010000000000080000000400000020040100"
    "000000000c0000000400000020020100e8030000e8030000"
)
assert len(_BINK_HEADER) == 168, len(_BINK_HEADER)

# Blank page ink.bink (213 bytes — fixed header + empty per-page block, no strokes).
_BLANK_BINK = bytes.fromhex(
    "42494e4b000500000000010000000400000001000000582004010001000000020000006d6d"
    "01000000592004010001000000020000006d6d0100000046200401000000000001000000"
    "542002010001000000020000006d734400000004000000000000000000000008000000"
    "200401000400000000000000080000002004010000000000080000000400000020040100"
    "000000000c0000000400000020020100e8030000e8030000"
    "030000000000000000000000000000000000000000000000000000000000fe0000080000"
    "000000000000000000"
)
assert len(_BLANK_BINK) == 213, len(_BLANK_BINK)

# JSON blob embedded in recognition section (143 bytes).
_RECOG_JSON = (
    b'{\n "DWShape": "freedraw",\n "DWLimited": true,\n'
    b' "DWContentFieldName": "1/Drawing",\n "DWBeautified": false,\n'
    b' "DWContainedBy": -1,\n "DWTagId": 6\n}'
)

# Fixed tail that follows the JSON blob in the recognition section.
_RECOG_TAIL = bytes.fromhex(
    "00000000060000000000000005000000494e505554"
    "01000000030000000000000005ff930001000000000000006900000008000000000000000e"
    "0000004c41594f55545f5354524f4b4553"
    "01000000030000000000000005ff930001000000000000000b00000009000000000000000b"
    "0000000000000001000000030000000000000005ff93000100000000fe0000080000000000"
    "000000000000"
)

# Recognition section marker.
_RECOG_MARKER = b"\x00\x00\x00\x10\x00\x00\x00active-pen-input"

# ---------------------------------------------------------------------------
# Pen style tables
# ---------------------------------------------------------------------------

_TOOLS = ["ballpoint", "brush", "highlighter", "calligraphic", "fountain"]

_TOOL_WIDTHS: dict[str, list[float]] = {
    "ballpoint":    [0.3, 0.5, 0.7, 0.85, 1.3],
    "brush":        [0.5, 1.0, 2.0, 4.0, 8.0],
    "highlighter":  [1.8, 2.8, 4.5, 5.2, 6.5],
    "calligraphic": [0.3, 0.6, 1.0, 2.0, 3.5],
    "fountain":     [0.3, 0.5, 0.7, 0.85, 1.3],
}

# ---------------------------------------------------------------------------
# Page geometry (Kobo Sage = cadmus = 1440×1920 @ 300 dpi)
# ---------------------------------------------------------------------------

_WIDTH_PX  = 1440
_HEIGHT_PX = 1920
_DPI_X     = 300
_DPI_Y     = 300
_WIDTH_MM  = _WIDTH_PX  / _DPI_X * 25.4   # 121.92 mm
_HEIGHT_MM = _HEIGHT_PX / _DPI_Y * 25.4   # 162.56 mm

# ---------------------------------------------------------------------------
# Stroke layout: 5×5 tool×width grid + 1 color-sweep row = 30 strokes
# ---------------------------------------------------------------------------

_N_TOOL_ROWS  = 5
_N_WIDTH_COLS = 5
_N_COLOR_COLS = 5

_MARGIN_LEFT   = 8.0
_MARGIN_TOP    = 8.0
_CELL_W = (_WIDTH_MM  - _MARGIN_LEFT - 4.0) / _N_WIDTH_COLS
_CELL_H = (_HEIGHT_MM - _MARGIN_TOP  - 4.0) / (_N_TOOL_ROWS + 1)

_STROKE_LEN_MM  = 16.0
_STROKE_SAMPLES = 50
# Steady drawing force matching real device exports (~78); the renderer's brush
# pressure model treats this as the calibrated full-width force.
_STROKE_FORCE   = 78

_DX_PER_SAMPLE = int(round(_STROKE_LEN_MM / _STROKE_SAMPLES / 0.002))
_DY_PER_SAMPLE = 0


def _cell_xy(row: int, col: int) -> tuple[float, float]:
    x = _MARGIN_LEFT + col * _CELL_W + (_CELL_W - _STROKE_LEN_MM) / 2
    y = _MARGIN_TOP + row * _CELL_H + _CELL_H / 2
    return x, y


def _build_strokes() -> list[tuple[str, int, int, float, float]]:
    strokes = []
    for row, tool in enumerate(_TOOLS):
        for col in range(_N_WIDTH_COLS):
            x, y = _cell_xy(row, col)
            strokes.append((tool, col, 0, x, y))
    color_row = _N_TOOL_ROWS
    for col in range(_N_COLOR_COLS):
        x, y = _cell_xy(color_row, col)
        strokes.append(("ballpoint", 2, col, x, y))
    return strokes


# ---------------------------------------------------------------------------
# BINK encoding helpers
# ---------------------------------------------------------------------------

def _encode_stroke_data(n: int, dx: int, dy: int, force: int) -> bytes:
    x_data = struct.pack(f"<{n}h", *([dx] * n))
    y_data = struct.pack(f"<{n}h", *([dy] * n))
    f_data = bytes([force] * n)
    return x_data + y_data + f_data


def _make_compact_header(ax: float, ay: float, n: int, dx0: int, dy0: int) -> bytes:
    h = bytearray(30)
    struct.pack_into("<f", h, 6, ax)
    struct.pack_into("<f", h, 10, ay)
    h[16] = 0x49
    h[17] = 0x0c
    struct.pack_into("<H", h, 20, n)
    struct.pack_into("<h", h, 26, dx0)
    struct.pack_into("<h", h, 28, dy0)
    return bytes(h)


def _make_page_metadata(
    num_strokes: int, ax1: float, ay1: float, n1: int, dx0: int, dy0: int
) -> bytes:
    meta = bytearray(45)
    struct.pack_into("<I", meta, 0, 3)
    meta[5] = min(num_strokes, 255)
    struct.pack_into("<I", meta, 16, 9)
    struct.pack_into("<f", meta, 21, ax1)
    struct.pack_into("<f", meta, 25, ay1)
    struct.pack_into("<H", meta, 35, n1)
    struct.pack_into("<h", meta, 41, dx0)
    struct.pack_into("<h", meta, 43, dy0)
    return bytes(meta)


def _label_entry(name: str, u32_6: int = 12, u32_7: int = 0, u32_8: int = 0) -> bytes:
    nb = name.encode("ascii")
    hdr = struct.pack("<IIIIIIIIII", 1, 3, 0, 0x0093FF05, 1, 0, u32_6, u32_7, u32_8, len(nb))
    return hdr + nb


def _build_recog_section(style_labels: list[str]) -> bytes:
    parts: list[bytes] = [_RECOG_MARKER]
    for lbl in style_labels:
        parts.append(_label_entry(lbl, 12, 0, 0))
    parts.append(_label_entry("INPUT",            0, 12, 1))
    parts.append(_label_entry("NON_TEXT_STROKES", 0, 103, 3))
    parts.append(_label_entry("DIAGRAM",          0, 103, 5))
    json_hdr = struct.pack("<IIIIII", 1, 3, 0, 0x0093FF05, 1, len(_RECOG_JSON))
    parts.append(json_hdr + _RECOG_JSON)
    parts.append(_RECOG_TAIL)
    return b"".join(parts)


def _build_ink_bink(strokes: list[tuple[str, int, int, float, float]]) -> bytes:
    ink = io.BytesIO()
    ink.write(_BINK_HEADER)
    tool0, w0, c0, x0, y0 = strokes[0]
    ink.write(_make_page_metadata(
        len(strokes), x0, y0, _STROKE_SAMPLES, _DX_PER_SAMPLE, _DY_PER_SAMPLE
    ))
    ink.write(_encode_stroke_data(_STROKE_SAMPLES, _DX_PER_SAMPLE, _DY_PER_SAMPLE, _STROKE_FORCE))
    for _, _, _, x, y in strokes[1:]:
        ink.write(_make_compact_header(x, y, _STROKE_SAMPLES, _DX_PER_SAMPLE, _DY_PER_SAMPLE))
        ink.write(_encode_stroke_data(_STROKE_SAMPLES, _DX_PER_SAMPLE, _DY_PER_SAMPLE, _STROKE_FORCE))
    labels = [f"{tool}-{w}-{c}" for tool, w, c, _, _ in strokes]
    ink.write(_build_recog_section(labels))
    return ink.getvalue()


# ---------------------------------------------------------------------------
# Metadata helpers
# ---------------------------------------------------------------------------

def _random_page_id() -> str:
    return "".join(random.choices(string.ascii_lowercase, k=8))


def _now_str() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")


def _make_doc_meta_json(content_pid: str, blank_pid: str) -> str:
    now = _now_str()
    return json.dumps({
        "format-version": "4.0",
        "Document_Version": "1.11",
        "OS": "Linux",
        "languageLocaleIdentifier": "en_US",
        "iink-user-metadata": {
            "kobo": {
                "createdApplicationVersion": "4.38.23429",
                "modifiedApplicationVersion": "4.38.23429",
                "locale": "en",
                "dpi": {"x": _DPI_X, "y": _DPI_Y},
                "geometry": {"width": _WIDTH_PX, "height": _HEIGHT_PX},
                "device": "cadmus",
            }
        },
        "Application": "iink",
        "Application_Version": "2.0.6",
        "lastModificationDate": now,
    }, indent=1)


def _make_rel_json(content_pid: str, blank_pid: str) -> str:
    return json.dumps({
        "pages": {
            content_pid: {"version": 5},
            blank_pid: {"version": 5},
        },
        "objects": {
            "rectangle/1": {content_pid: {"refCount": 1}},
        },
    }, indent=1)


def _make_content_page_meta_json() -> str:
    now = _now_str()
    return json.dumps({
        "creationDate": now,
        "pageHasContent": True,
        "Document_Version": "1.11",
        "Type": "Raw Content",
        "languageLocaleIdentifier": "en_US",
        "Diagram_Version": [1, 6],
        "iink-metadata": {
            "renderer": {"stroker": {"real-pressure-factor": 1}}
        },
        "iink-user-metadata": {
            "kobo": {"backgroundType": "None"}
        },
        "lastModificationDate": now,
    }, indent=1)


def _make_blank_page_meta_json() -> str:
    now = _now_str()
    return json.dumps({
        "creationDate": now,
        "pageHasContent": True,
        "Document_Version": "1.11",
        "Type": "Raw Content",
        "iink-user-metadata": {
            "kobo": {"backgroundType": "None"}
        },
        "lastModificationDate": now,
    }, indent=1)


def _patch_index_bdom(template: bytes, old_content_pid: str, old_blank_pid: str,
                      new_content_pid: str, new_blank_pid: str) -> bytes:
    result = template.replace(old_content_pid.encode(), new_content_pid.encode(), 1)
    result = result.replace(old_blank_pid.encode(), new_blank_pid.encode(), 1)
    return result


# ---------------------------------------------------------------------------
# Main generator
# ---------------------------------------------------------------------------

def generate_nebo(output_path: str) -> None:
    random.seed(42)
    content_pid = _random_page_id()
    blank_pid   = _random_page_id()
    strokes     = _build_strokes()

    with zipfile.ZipFile(_TEMPLATE_NEBO) as tmpl:
        index_bdom   = tmpl.read("index.bdom")
        content_bdom = tmpl.read(f"pages/{_TEMPLATE_CONTENT_PID}/page.bdom")
        blank_bdom   = tmpl.read(f"pages/{_TEMPLATE_BLANK_PID}/page.bdom")
        style_css    = tmpl.read(f"pages/{_TEMPLATE_CONTENT_PID}/style.css")

    index_bdom = _patch_index_bdom(
        index_bdom, _TEMPLATE_CONTENT_PID, _TEMPLATE_BLANK_PID, content_pid, blank_pid
    )
    ink_bytes = _build_ink_bink(strokes)

    with zipfile.ZipFile(output_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("meta.json",  _make_doc_meta_json(content_pid, blank_pid))
        zf.writestr("rel.json",   _make_rel_json(content_pid, blank_pid))
        zf.writestr("index.bdom", index_bdom)
        zf.writestr(f"pages/{content_pid}/ink.bink",  ink_bytes)
        zf.writestr(f"pages/{content_pid}/page.bdom", content_bdom)
        zf.writestr(f"pages/{content_pid}/meta.json", _make_content_page_meta_json())
        zf.writestr(f"pages/{content_pid}/style.css", style_css)
        zf.writestr(f"pages/{blank_pid}/ink.bink",    _BLANK_BINK)
        zf.writestr(f"pages/{blank_pid}/page.bdom",   blank_bdom)
        zf.writestr(f"pages/{blank_pid}/meta.json",   _make_blank_page_meta_json())

    print(f"Generated: {output_path}")
    print(f"  Content page:  {content_pid}")
    print(f"  Blank page:    {blank_pid}")
    print(f"  Strokes:       {len(strokes)}")
    print(f"  ink.bink:      {len(ink_bytes)} bytes")

    from nebo.container import load_document
    doc = load_document(output_path)
    decoded = len(doc.pages[0].strokes) if doc.pages else 0
    if decoded == len(strokes):
        print(f"  Decoded:       {decoded} strokes ✓")
    else:
        print(f"  Decoded:       {decoded} strokes ← MISMATCH (expected {len(strokes)})")


if __name__ == "__main__":
    import sys
    out = sys.argv[1] if len(sys.argv) > 1 else "samples/synthetic_sweep.nebo"
    generate_nebo(out)
