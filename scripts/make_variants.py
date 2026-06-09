"""Generate V1–V4 structural variants of a real .nebo file for device bisection.

V1: byte-identical re-zip of one horizontal line.nebo (validates container writing)
V2: V1 + new random page IDs (validates ID substitution)
V3: V2 + ink.bink replaced with synthetic single-stroke (validates BINK writer)
V4: V2 + ink.bink replaced with full 30-stroke sweep (validates style sweep + recog)

Copy all variants to the device and check which ones appear in the notebook library.
The first failing rung reveals the blocking structural requirement.

Usage:
    uv run python scripts/make_variants.py
"""

from __future__ import annotations

import io
import json
import random
import string
import struct
import zipfile
from pathlib import Path

SOURCE = Path("samples/one horizontal line.nebo")
OUT    = Path("samples/variants")
OUT.mkdir(exist_ok=True)

# Content and blank page IDs in the source file.
_SRC_CONTENT_PID = "vwlajnma"
_SRC_BLANK_PID   = "mkucdyef"

# ---------------------------------------------------------------------------
# BINK constants (same as gen_nebo.py)
# ---------------------------------------------------------------------------

_BINK_HEADER = bytes.fromhex(
    "42494e4b000500000000010000000400000001000000582004010001000000020000006d6d"
    "01000000592004010001000000020000006d6d0100000046200401000000000001000000"
    "542002010001000000020000006d734400000004000000000000000000000008000000"
    "200401000400000000000000080000002004010000000000080000000400000020040100"
    "000000000c0000000400000020020100e8030000e8030000"
)

_RECOG_JSON = (
    b'{\n "DWShape": "freedraw",\n "DWLimited": true,\n'
    b' "DWContentFieldName": "1/Drawing",\n "DWBeautified": false,\n'
    b' "DWContainedBy": -1,\n "DWTagId": 6\n}'
)
_RECOG_TAIL = bytes.fromhex(
    "00000000060000000000000005000000494e505554"
    "01000000030000000000000005ff930001000000000000006900000008000000000000000e"
    "0000004c41594f55545f5354524f4b4553"
    "01000000030000000000000005ff930001000000000000000b00000009000000000000000b"
    "0000000000000001000000030000000000000005ff93000100000000fe0000080000000000"
    "000000000000"
)
_RECOG_MARKER = b"\x00\x00\x00\x10\x00\x00\x00active-pen-input"

_TOOLS = ["ballpoint", "brush", "highlighter", "calligraphic", "fountain"]
_WIDTH_MM  = 1440 / 300 * 25.4
_HEIGHT_MM = 1920 / 300 * 25.4
_N_TOOL_ROWS = 5; _N_WIDTH_COLS = 5; _N_COLOR_COLS = 5
_MARGIN_LEFT = 8.0; _MARGIN_TOP = 8.0
_CELL_W = (_WIDTH_MM  - _MARGIN_LEFT - 4.0) / _N_WIDTH_COLS
_CELL_H = (_HEIGHT_MM - _MARGIN_TOP  - 4.0) / (_N_TOOL_ROWS + 1)
_STROKE_LEN_MM = 16.0; _STROKE_SAMPLES = 50; _STROKE_FORCE = 78
_DX = int(round(_STROKE_LEN_MM / _STROKE_SAMPLES / 0.002)); _DY = 0


def _random_pid() -> str:
    return "".join(random.choices(string.ascii_lowercase, k=8))


def _rename_pids(data: dict[str, bytes], old_c: str, old_b: str,
                 new_c: str, new_b: str) -> dict[str, bytes]:
    result: dict[str, bytes] = {}
    for name, blob in data.items():
        new_name = name.replace(old_c, new_c).replace(old_b, new_b)
        new_blob = blob.replace(old_c.encode(), new_c.encode()).replace(
            old_b.encode(), new_b.encode()
        )
        result[new_name] = new_blob
    return result


def _encode_stroke_data(n: int, dx: int, dy: int, force: int) -> bytes:
    return struct.pack(f"<{n}h", *([dx] * n)) + struct.pack(f"<{n}h", *([dy] * n)) + bytes([force] * n)


def _compact_header(ax: float, ay: float, n: int) -> bytes:
    h = bytearray(30)
    struct.pack_into("<f", h, 6, ax); struct.pack_into("<f", h, 10, ay)
    h[16] = 0x49; h[17] = 0x0c
    struct.pack_into("<H", h, 20, n); struct.pack_into("<h", h, 26, _DX)
    return bytes(h)


def _page_meta_block(n_strokes: int, ax: float, ay: float, n1: int) -> bytes:
    m = bytearray(45)
    struct.pack_into("<I", m, 0, 3); m[5] = min(n_strokes, 255)
    struct.pack_into("<I", m, 16, 9)
    struct.pack_into("<f", m, 21, ax); struct.pack_into("<f", m, 25, ay)
    struct.pack_into("<H", m, 35, n1); struct.pack_into("<h", m, 41, _DX)
    return bytes(m)


def _label_entry(name: str) -> bytes:
    nb = name.encode()
    return struct.pack("<IIIIIIIIII", 1, 3, 0, 0x0093FF05, 1, 0, 12, 0, 0, len(nb)) + nb


def _build_sweep_ink() -> tuple[bytes, list[tuple[str, int, int, float, float]]]:
    strokes = []
    for row, tool in enumerate(_TOOLS):
        for col in range(_N_WIDTH_COLS):
            x = _MARGIN_LEFT + col * _CELL_W + (_CELL_W - _STROKE_LEN_MM) / 2
            y = _MARGIN_TOP + row * _CELL_H + _CELL_H / 2
            strokes.append((tool, col, 0, x, y))
    for col in range(_N_COLOR_COLS):
        x = _MARGIN_LEFT + col * _CELL_W + (_CELL_W - _STROKE_LEN_MM) / 2
        y = _MARGIN_TOP + (_N_TOOL_ROWS) * _CELL_H + _CELL_H / 2
        strokes.append(("ballpoint", 2, col, x, y))

    buf = io.BytesIO()
    buf.write(_BINK_HEADER)
    _, _, _, x0, y0 = strokes[0]
    buf.write(_page_meta_block(len(strokes), x0, y0, _STROKE_SAMPLES))
    buf.write(_encode_stroke_data(_STROKE_SAMPLES, _DX, _DY, _STROKE_FORCE))
    for _, _, _, x, y in strokes[1:]:
        buf.write(_compact_header(x, y, _STROKE_SAMPLES))
        buf.write(_encode_stroke_data(_STROKE_SAMPLES, _DX, _DY, _STROKE_FORCE))
    labels = [f"{t}-{w}-{c}" for t, w, c, _, _ in strokes]
    parts = [_RECOG_MARKER] + [_label_entry(l) for l in labels]
    for name, u6, u7, u8 in [("INPUT",0,12,1),("NON_TEXT_STROKES",0,103,3),("DIAGRAM",0,103,5)]:
        nb = name.encode()
        parts.append(struct.pack("<IIIIIIIIII",1,3,0,0x0093FF05,1,0,u6,u7,u8,len(nb))+nb)
    json_hdr = struct.pack("<IIIIII", 1, 3, 0, 0x0093FF05, 1, len(_RECOG_JSON))
    parts += [json_hdr + _RECOG_JSON, _RECOG_TAIL]
    buf.write(b"".join(parts))
    return buf.getvalue(), strokes


def _build_single_stroke_ink() -> bytes:
    buf = io.BytesIO()
    buf.write(_BINK_HEADER)
    x0, y0 = 30.0, 80.0
    buf.write(_page_meta_block(1, x0, y0, _STROKE_SAMPLES))
    buf.write(_encode_stroke_data(_STROKE_SAMPLES, _DX, _DY, _STROKE_FORCE))
    lbl = b"ballpoint-1-0"
    hdr = struct.pack("<IIIIIIIIII", 1, 3, 0, 0x0093FF05, 1, 0, 12, 0, 0, len(lbl))
    parts = [_RECOG_MARKER, hdr + lbl]
    for name, u6, u7, u8 in [("INPUT",0,12,1),("NON_TEXT_STROKES",0,103,3),("DIAGRAM",0,103,5)]:
        nb = name.encode()
        parts.append(struct.pack("<IIIIIIIIII",1,3,0,0x0093FF05,1,0,u6,u7,u8,len(nb))+nb)
    json_hdr = struct.pack("<IIIIII", 1, 3, 0, 0x0093FF05, 1, len(_RECOG_JSON))
    parts += [json_hdr + _RECOG_JSON, _RECOG_TAIL]
    buf.write(b"".join(parts))
    return buf.getvalue()


def write_zip(path: Path, entries: dict[str, bytes], compress: bool = True) -> None:
    comp = zipfile.ZIP_DEFLATED if compress else zipfile.ZIP_STORED
    with zipfile.ZipFile(path, "w", comp) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    print(f"  {path.name}: {path.stat().st_size} bytes, {len(entries)} entries")


def main() -> None:
    random.seed(99)

    with zipfile.ZipFile(SOURCE) as src:
        entries = {info.filename: src.read(info.filename) for info in src.infolist()}

    print("Generating bisection ladder in samples/variants/")
    print()

    # V1: byte-identical re-zip (DEFLATE compression, same order)
    print("V1: re-zip of source (validates container writing)")
    write_zip(OUT / "v1_rezip.nebo", entries, compress=True)

    # V2: V1 + new page IDs
    print("V2: new page IDs (validates ID substitution)")
    new_c, new_b = _random_pid(), _random_pid()
    entries_v2 = _rename_pids(entries, _SRC_CONTENT_PID, _SRC_BLANK_PID, new_c, new_b)
    write_zip(OUT / "v2_new_ids.nebo", entries_v2, compress=True)

    # V3: V2 + synthetic single-stroke ink.bink
    print("V3: synthetic 1-stroke ink (validates BINK writer)")
    entries_v3 = dict(entries_v2)
    entries_v3[f"pages/{new_c}/ink.bink"] = _build_single_stroke_ink()
    write_zip(OUT / "v3_single_stroke.nebo", entries_v3, compress=True)

    # V4: V2 + 30-stroke sweep ink.bink
    print("V4: 30-stroke sweep ink (validates full sweep + recog section)")
    sweep_ink, _ = _build_sweep_ink()
    entries_v4 = dict(entries_v2)
    entries_v4[f"pages/{new_c}/ink.bink"] = sweep_ink
    write_zip(OUT / "v4_sweep_ink.nebo", entries_v4, compress=True)

    print()
    print("Copy to device: cp samples/variants/*.nebo '/run/media/s/KOBOeReader/My Notebooks/'")
    print("Check which appear in the library to identify the first failing rung.")


if __name__ == "__main__":
    main()
