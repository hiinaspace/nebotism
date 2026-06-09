"""Generate a synthetic .nebo file sweeping known pen styles in a grid.

Produces a single-page file with one short horizontal stroke per combination
of tool × width index (5 × 5 = 25 strokes), plus a color sweep row (5 strokes).
Load the file on the device and export a GT PNG to validate decoder output.

Usage:
    uv run python scripts/gen_nebo.py [output.nebo]
"""

from __future__ import annotations

import io
import json
import math
import random
import string
import struct
import zipfile
from datetime import datetime, timezone
from pathlib import Path

# ---------------------------------------------------------------------------
# Template blobs copied verbatim from blank.nebo / two-strokes.nebo
# ---------------------------------------------------------------------------

# BINK file header: magic + version + channels + preamble (bytes 0-167).
_BINK_HEADER = bytes.fromhex(
    "42494e4b000500000000010000000400000001000000582004010001000000020000006d6d"
    "01000000592004010001000000020000006d6d0100000046200401000000000001000000"
    "542002010001000000020000006d734400000004000000000000000000000008000000"
    "200401000400000000000000080000002004010000000000080000000400000020040100"
    "000000000c0000000400000020020100e8030000e8030000"
)
assert len(_BINK_HEADER) == 168, len(_BINK_HEADER)

# index.bdom from blank.nebo with page ID "seknzidd" at byte 209.
_INDEX_BDOM_TEMPLATE = bytes.fromhex(
    "42444f4d00020000"
    "0000040000007061676508000000646f63756d656e74020000006964070000006f626a6563"
    "74732c000000687474703a2f2f7777772e6d797363726970742e636f6d2f6e732f6d79736372"
    "6970742f646f63756d656e74050000007469746c65050000007061676573ff000000040302"
    "000000000000002c000000687474703a2f2f7777772e6d797363726970742e636f6d2f6e73"
    "2f6d797363726970742f646f63756d656e74ff000000ff0307000000ff000000ff0301000000"
    "ff0000000003000000010800000073656b6e7a696464ffffff0304000000ff000000ffffffff"
)
_BDOM_PID_OFFSET = 209  # byte offset of "seknzidd" in _INDEX_BDOM_TEMPLATE

# JSON blob embedded in recognition section (143 bytes).
_RECOG_JSON = (
    b'{\n "DWShape": "freedraw",\n "DWLimited": true,\n'
    b' "DWContentFieldName": "1/Drawing",\n "DWBeautified": false,\n'
    b' "DWContainedBy": -1,\n "DWTagId": 6\n}'
)

# Fixed tail that follows the JSON blob in the recognition section.
# Derived from the two-strokes.nebo sample.
_RECOG_TAIL = bytes.fromhex(
    "00000000060000000000000005000000494e505554"
    "01000000030000000000000005ff930001000000000000006900000008000000000000000e"
    "0000004c41594f55545f5354524f4b4553"
    "01000000030000000000000005ff930001000000000000000b00000009000000000000000b"
    "0000000000000001000000030000000000000005ff93000100000000fe0000080000000000"
    "000000000000"
)

# ---------------------------------------------------------------------------
# Pen style tables (from ink.py / FORMAT.md)
# ---------------------------------------------------------------------------

_TOOLS = ["ballpoint", "brush", "highlighter", "calligraphic", "fountain"]

_TOOL_WIDTHS: dict[str, list[float]] = {
    "ballpoint":   [0.3, 0.5, 0.7, 0.85, 1.3],
    "brush":       [0.5, 1.0, 2.0, 4.0, 8.0],
    "highlighter": [1.8, 2.8, 4.5, 5.2, 6.5],
    "calligraphic":[0.3, 0.6, 1.0, 2.0, 3.5],
    "fountain":    [0.3, 0.5, 0.7, 0.85, 1.3],
}

_COLORS = [(0, 0, 0, 255), (82, 82, 82, 255), (134, 134, 134, 255),
           (178, 178, 178, 255), (218, 218, 218, 255)]

# ---------------------------------------------------------------------------
# Page geometry (Kobo Sage = cadmus = 1440×1920 @ 300 dpi)
# ---------------------------------------------------------------------------

_WIDTH_PX   = 1440
_HEIGHT_PX  = 1920
_DPI_X      = 300
_DPI_Y      = 300
_WIDTH_MM   = _WIDTH_PX  / _DPI_X * 25.4   # 121.92 mm
_HEIGHT_MM  = _HEIGHT_PX / _DPI_Y * 25.4   # 162.56 mm

# ---------------------------------------------------------------------------
# Stroke layout
# ---------------------------------------------------------------------------

# Grid: row = tool index (0..4), col = width index (0..4).
# An extra row at the bottom sweeps colors (ballpoint, width 2, colors 0..4).
_N_TOOL_ROWS   = 5
_N_WIDTH_COLS  = 5
_N_COLOR_COLS  = 5  # extra row

_MARGIN_LEFT   = 8.0   # mm
_MARGIN_TOP    = 8.0   # mm
_CELL_W        = (_WIDTH_MM  - _MARGIN_LEFT - 4.0) / _N_WIDTH_COLS   # ≈ 21.9 mm
_CELL_H        = (_HEIGHT_MM - _MARGIN_TOP  - 4.0) / (_N_TOOL_ROWS + 1)  # ≈ 25.0 mm

_STROKE_LEN_MM = 16.0   # horizontal line length (mm)
_STROKE_SAMPLES = 50    # number of delta samples per stroke
_STROKE_FORCE  = 5

# Delta per sample in int16 units (0.001 mm / unit).
_DX_PER_SAMPLE = int(round(_STROKE_LEN_MM / _STROKE_SAMPLES / 0.001))  # units
_DY_PER_SAMPLE = 0


def _cell_xy(row: int, col: int) -> tuple[float, float]:
    """Return (x_start_mm, y_center_mm) for cell (row, col)."""
    x = _MARGIN_LEFT + col * _CELL_W + (_CELL_W - _STROKE_LEN_MM) / 2
    y = _MARGIN_TOP + row * _CELL_H + _CELL_H / 2
    return x, y


def _build_strokes() -> list[tuple[str, int, int, float, float]]:
    """Return list of (tool, width_idx, color_idx, x_start_mm, y_mm) for each stroke."""
    strokes = []
    # 5×5 tool × width grid (all black)
    for row, tool in enumerate(_TOOLS):
        for col in range(_N_WIDTH_COLS):
            x, y = _cell_xy(row, col)
            strokes.append((tool, col, 0, x, y))
    # Color sweep row (ballpoint, width=2, colors 0..4)
    color_row = _N_TOOL_ROWS
    for col, color_idx in enumerate(range(_N_COLOR_COLS)):
        x, y = _cell_xy(color_row, col)
        strokes.append(("ballpoint", 2, color_idx, x, y))
    return strokes


# ---------------------------------------------------------------------------
# BINK encoding helpers
# ---------------------------------------------------------------------------

def _encode_stroke_data(n: int, dx: int, dy: int, force: int) -> bytes:
    """Block-layout delta data for a stroke with constant-delta samples."""
    x_data = struct.pack(f"<{n}h", *([dx] * n))
    y_data = struct.pack(f"<{n}h", *([dy] * n))
    f_data = bytes([force] * n)
    return x_data + y_data + f_data


def _make_compact_header(ax: float, ay: float, n: int, dx0: int, dy0: int) -> bytes:
    """30-byte type-B compact stroke header."""
    h = bytearray(30)
    # +0..+3: unknown, leave zero
    # +4..+5: 0x0000
    struct.pack_into("<f", h, 6, ax)
    struct.pack_into("<f", h, 10, ay)
    # +14..+15: session ID, leave zero
    h[16] = 0x49  # magic
    h[17] = 0x0c
    # +18..+19: 0x0000
    struct.pack_into("<H", h, 20, n)
    # +22..+25: 0x00000000
    struct.pack_into("<h", h, 26, dx0)
    struct.pack_into("<h", h, 28, dy0)
    return bytes(h)


def _make_page_metadata(
    num_strokes: int, ax1: float, ay1: float,
    n1: int, dx0: int, dy0: int,
) -> bytes:
    """45-byte per-page metadata block (bytes 168–212 of ink.bink)."""
    meta = bytearray(45)
    struct.pack_into("<I", meta, 0, 3)         # block type = 3
    meta[5] = min(num_strokes, 255)             # stroke count hint at byte 173
    struct.pack_into("<I", meta, 16, 9)         # unknown u32 = 9
    # byte 20 (=188): padding zero
    struct.pack_into("<f", meta, 21, ax1)       # anchor X  (byte 189)
    struct.pack_into("<f", meta, 25, ay1)       # anchor Y  (byte 193)
    # bytes 29-32: session ID (zeros)
    # bytes 33-34: u16=0
    struct.pack_into("<H", meta, 35, n1)        # sample count  (byte 203)
    # bytes 37-40: zeros
    struct.pack_into("<h", meta, 41, dx0)       # first ΔX  (byte 209)
    struct.pack_into("<h", meta, 43, dy0)       # first ΔY  (byte 211)
    return bytes(meta)


# ---------------------------------------------------------------------------
# Recognition section helpers
# ---------------------------------------------------------------------------

_RECOG_MARKER = b"\x00\x00\x00\x10\x00\x00\x00active-pen-input"


def _label_entry(name: str, u32_6: int = 12, u32_7: int = 0, u32_8: int = 0) -> bytes:
    nb = name.encode("ascii")
    hdr = struct.pack("<IIIIIIIIII",
        1, 3, 0, 0x0093ff05,
        1, 0, u32_6, u32_7, u32_8,
        len(nb))
    return hdr + nb


def _build_recog_section(style_labels: list[str]) -> bytes:
    parts: list[bytes] = [_RECOG_MARKER]
    for lbl in style_labels:
        parts.append(_label_entry(lbl, 12, 0, 0))
    parts.append(_label_entry("INPUT",            0, 12, 1))
    parts.append(_label_entry("NON_TEXT_STROKES", 0, 103, 3))
    parts.append(_label_entry("DIAGRAM",          0, 103, 5))
    # JSON entry (6 u32s)
    json_hdr = struct.pack("<IIIIII", 1, 3, 0, 0x0093ff05, 1, len(_RECOG_JSON))
    parts.append(json_hdr + _RECOG_JSON)
    parts.append(_RECOG_TAIL)
    return b"".join(parts)


# ---------------------------------------------------------------------------
# Main generator
# ---------------------------------------------------------------------------

def _random_page_id() -> str:
    return "".join(random.choices(string.ascii_lowercase, k=8))


def generate_nebo(output_path: str) -> None:
    random.seed(42)
    page_id = _random_page_id()
    strokes = _build_strokes()
    n_strokes = len(strokes)

    # ---- ink.bink ----
    ink = io.BytesIO()

    # Fixed BINK header (bytes 0-167)
    ink.write(_BINK_HEADER)

    # Per-page metadata (bytes 168-212) for stroke 0
    tool0, w0, c0, x0, y0 = strokes[0]
    meta = _make_page_metadata(
        num_strokes=n_strokes,
        ax1=x0, ay1=y0,
        n1=_STROKE_SAMPLES,
        dx0=_DX_PER_SAMPLE, dy0=_DY_PER_SAMPLE,
    )
    ink.write(meta)

    # Stroke 0 data (at byte 213)
    ink.write(_encode_stroke_data(_STROKE_SAMPLES, _DX_PER_SAMPLE, _DY_PER_SAMPLE, _STROKE_FORCE))

    # Strokes 1..N-1 as type-B compact headers
    for tool, w_idx, c_idx, x, y in strokes[1:]:
        ink.write(_make_compact_header(x, y, _STROKE_SAMPLES, _DX_PER_SAMPLE, _DY_PER_SAMPLE))
        ink.write(_encode_stroke_data(_STROKE_SAMPLES, _DX_PER_SAMPLE, _DY_PER_SAMPLE, _STROKE_FORCE))

    # Recognition section: one label per stroke
    style_labels = [
        f"{tool}-{w_idx}-{c_idx}"
        for tool, w_idx, c_idx, _, _ in strokes
    ]
    ink.write(_build_recog_section(style_labels))
    ink_bytes = ink.getvalue()

    # ---- index.bdom: substitute page ID ----
    index_bdom = bytearray(_INDEX_BDOM_TEMPLATE)
    index_bdom[_BDOM_PID_OFFSET:_BDOM_PID_OFFSET + 8] = page_id.encode("ascii")
    index_bdom = bytes(index_bdom)

    # ---- meta.json ----
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")
    meta_json = {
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
    }

    # ---- rel.json ----
    rel_json = {
        "pages": {page_id: {"version": 5}},
        "objects": {"rectangle/1": {page_id: {"refCount": 1}}},
    }

    # ---- page.bdom (copy from blank — no page-specific content) ----
    with zipfile.ZipFile("samples/blank.nebo") as z:
        page_bdom = z.read("pages/seknzidd/page.bdom")

    # ---- assemble ZIP ----
    with zipfile.ZipFile(output_path, "w", zipfile.ZIP_STORED) as zf:
        zf.writestr("meta.json",   json.dumps(meta_json, indent=1))
        zf.writestr("rel.json",    json.dumps(rel_json, indent=1))
        zf.writestr("index.bdom",  index_bdom)
        zf.writestr(f"pages/{page_id}/ink.bink",  ink_bytes)
        zf.writestr(f"pages/{page_id}/page.bdom", page_bdom)

    print(f"Generated: {output_path}")
    print(f"  Page ID:  {page_id}")
    print(f"  Strokes:  {n_strokes}")
    print(f"  ink.bink: {len(ink_bytes)} bytes")

    # ---- quick self-check ----
    from nebo.container import load_document
    doc = load_document(output_path)
    decoded = len(doc.pages[0].strokes)
    labels = [(s.tool, s.width_mm, s.color[0]) for s in doc.pages[0].strokes]
    if decoded == n_strokes:
        print(f"  Decoded:  {decoded} strokes ✓")
    else:
        print(f"  Decoded:  {decoded} strokes ← MISMATCH (expected {n_strokes})")
    for i, (s, lbl) in enumerate(zip(doc.pages[0].strokes, labels)):
        exp = strokes[i]
        print(f"    [{i:2d}] {exp[0]:12s} w={exp[1]} c={exp[2]} "
              f"→ tool={s.tool:12s} w={s.width_mm:.2f}mm color={s.color[0]}")


if __name__ == "__main__":
    import sys
    out = sys.argv[1] if len(sys.argv) > 1 else "samples/synthetic_sweep.nebo"
    generate_nebo(out)
