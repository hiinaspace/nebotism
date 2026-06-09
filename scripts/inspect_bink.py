"""Minimal BINK inspection helper: summary + per-stroke style labels.

Usage: uv run python scripts/inspect_bink.py <path.nebo> [page_id]
"""

from __future__ import annotations

import re
import struct
import sys
import zipfile

_LABEL_RE = re.compile(rb"([a-z]+(?:-[a-z]+)*)-(\d+)-(\d+)")


def hexdump(data: bytes, offset: int = 0, length: int = 64) -> None:
    chunk = data[offset : offset + length]
    for i in range(0, len(chunk), 16):
        row = chunk[i : i + 16]
        hex_part = " ".join(f"{b:02x}" for b in row)
        asc_part = "".join(chr(b) if 32 <= b < 127 else "." for b in row)
        print(f"  {offset+i:5d}: {hex_part:<47}  {asc_part}")


def inspect(path: str, page_id: str | None = None) -> None:
    with zipfile.ZipFile(path) as z:
        bink_paths = [n for n in z.namelist() if n.endswith("/ink.bink")]
        if page_id:
            bink_paths = [p for p in bink_paths if page_id in p]
        for bink_path in bink_paths:
            data = z.read(bink_path)
            print(f"\n=== {bink_path} ({len(data)} bytes) ===")

            ax = struct.unpack_from("<f", data, 189)[0]
            ay = struct.unpack_from("<f", data, 193)[0]
            n = struct.unpack_from("<H", data, 203)[0]
            count_or_ay = struct.unpack_from("<I", data, 193)[0]
            stroke_type = "dot" if count_or_ay < 100 else "freedraw"
            print(f"  type={stroke_type}  anchor=({ax:.2f}, {ay:.2f})mm  n={n}")

            recog_marker = b"\x00\x00\x00\x10\x00\x00\x00active-pen-input"
            recog_start = data.find(recog_marker, 213)
            print(f"  recog_start={recog_start if recog_start >= 0 else 'not found'}")

            if recog_start >= 0:
                labels = _LABEL_RE.findall(data[recog_start:])
                print(f"  labels ({len(labels)}):")
                for tool, w, c in labels:
                    print(f"    {tool.decode()}-{w.decode()}-{c.decode()}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    inspect(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
