"""Generate a device-bisection ladder of `.nebo` variants.

V1/V2 are accepted by the Kobo and render correctly; V3 (a from-scratch
synthetic `ink.bink`) is rejected.  This script now builds synthetic ink by
**patching a real template** `ink.bink` instead of constructing one from zeroed
scaffolding, and emits a finer sub-ladder to localize the field the device
validates:

  V1   re-zip of source                         (container writing)
  V2   V1 + new page IDs                         (ID substitution)
  V3a  V2 + real ink, only the delta block       (geometry writer; same N/anchor/recog)
       rewritten to draw a vertical line
  V3b  V2 + real ink, stroke sample count N       (N-field / recog-consistency check)
       changed (shorter stroke)
  V3c  V3a + recognition label text swapped        (label-text validation)
       (ballpoint-1-0 -> ballpoint-3-2, same len)

Copy all to the device; "appears in library and opens" is the pass signal.
The first failing rung names the enforced field.

Usage:
    uv run python scripts/make_variants.py
"""

from __future__ import annotations

import struct
import zipfile
from pathlib import Path

SOURCE = Path("samples/one horizontal line.nebo")
OUT = Path("samples/variants")
OUT.mkdir(exist_ok=True)

# Page IDs in the source file (content page + blank trailing page).
_SRC_CONTENT_PID = "vwlajnma"
_SRC_BLANK_PID = "mkucdyef"

_RECOG_MARKER = b"\x00\x00\x00\x10\x00\x00\x00active-pen-input"

# Per-page metadata field offsets, relative to the start of the 45-byte block
# at file offset 168 (i.e. file_offset - 168).
_META_ANCHOR_X = 189 - 168
_META_ANCHOR_Y = 193 - 168
_META_N = 203 - 168
_META_DX0 = 209 - 168
_META_DY0 = 211 - 168


class InkTemplate:
    """A real single-stroke `ink.bink`, patchable in place.

    Preserves every byte we do not understand (metadata 176-188, the pre-magic
    `d90e` session bytes, the recognition envelope) and exposes only the stroke
    geometry / label for rewriting.
    """

    def __init__(self, raw: bytes) -> None:
        self.raw = raw
        self.header = raw[0:168]
        self.meta = bytearray(raw[168:213])
        self.n1 = struct.unpack_from("<H", self.meta, _META_N)[0]
        self.anchor = (
            struct.unpack_from("<f", self.meta, _META_ANCHOR_X)[0],
            struct.unpack_from("<f", self.meta, _META_ANCHOR_Y)[0],
        )
        data_end = 213 + self.n1 * 5
        self.data = raw[213:data_end]
        recog_start = raw.find(_RECOG_MARKER, 213)
        assert recog_start == data_end, (recog_start, data_end)
        self.recog = raw[recog_start:]

    # --- helpers -----------------------------------------------------------
    @staticmethod
    def _pack_block(dx: list[int], dy: list[int], force: list[int]) -> bytes:
        n = len(dx)
        return struct.pack(f"<{n}h", *dx) + struct.pack(f"<{n}h", *dy) + bytes(force)

    def _split_block(self) -> tuple[list[int], list[int], list[int]]:
        n = self.n1
        dx = list(struct.unpack_from(f"<{n}h", self.data, 0))
        dy = list(struct.unpack_from(f"<{n}h", self.data, n * 2))
        force = list(self.data[n * 4 : n * 5])
        return dx, dy, force

    # --- variant builders --------------------------------------------------
    def with_deltas(self, dx: list[int], dy: list[int], force: list[int]) -> bytes:
        """V3a: same N / anchor / recog; only the delta block changes."""
        assert len(dx) == len(dy) == len(force) == self.n1
        meta = bytearray(self.meta)
        struct.pack_into("<h", meta, _META_DX0, dx[0])
        struct.pack_into("<h", meta, _META_DY0, dy[0])
        return self.header + bytes(meta) + self._pack_block(dx, dy, force) + self.recog

    def with_stroke_count(self, n: int, dx: list[int], dy: list[int], force: list[int]) -> bytes:
        """V3b: change N; patch the N field and regenerate the block. Recog verbatim."""
        assert len(dx) == len(dy) == len(force) == n
        meta = bytearray(self.meta)
        struct.pack_into("<H", meta, _META_N, n)
        struct.pack_into("<h", meta, _META_DX0, dx[0])
        struct.pack_into("<h", meta, _META_DY0, dy[0])
        return self.header + bytes(meta) + self._pack_block(dx, dy, force) + self.recog

    def with_label(self, new_label: bytes, ink: bytes) -> bytes:
        """V3c: swap the recognition label text (same length) in an existing ink blob."""
        old = b"ballpoint-1-0"
        assert len(new_label) == len(old), "label swap must preserve length for V3c"
        idx = ink.find(old)
        assert idx > 0, "template label not found"
        return ink[:idx] + new_label + ink[idx + len(old) :]


def _random_pid(seed: int) -> str:
    import random

    rng = random.Random(seed)
    return "".join(rng.choices("abcdefghijklmnopqrstuvwxyz", k=8))


def _rename_pids(
    data: dict[str, bytes], old_c: str, old_b: str, new_c: str, new_b: str
) -> dict[str, bytes]:
    result: dict[str, bytes] = {}
    for name, blob in data.items():
        new_name = name.replace(old_c, new_c).replace(old_b, new_b)
        new_blob = blob.replace(old_c.encode(), new_c.encode()).replace(
            old_b.encode(), new_b.encode()
        )
        result[new_name] = new_blob
    return result


def write_zip(path: Path, entries: dict[str, bytes]) -> None:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    print(f"  {path.name}: {path.stat().st_size} bytes, {len(entries)} entries")


def main() -> None:
    with zipfile.ZipFile(SOURCE) as src:
        entries = {info.filename: src.read(info.filename) for info in src.infolist()}

    tmpl = InkTemplate(entries[f"pages/{_SRC_CONTENT_PID}/ink.bink"])
    print(f"template: N={tmpl.n1} anchor={tmpl.anchor} recog={len(tmpl.recog)}B")
    print()

    print("Generating bisection ladder in samples/variants/")
    print()

    # V1: byte-identical re-zip (DEFLATE)
    print("V1: re-zip of source (validates container writing)")
    write_zip(OUT / "v1_rezip.nebo", entries)

    # V2: new page IDs
    print("V2: new page IDs (validates ID substitution)")
    new_c, new_b = _random_pid(1), _random_pid(2)
    entries_v2 = _rename_pids(entries, _SRC_CONTENT_PID, _SRC_BLANK_PID, new_c, new_b)
    write_zip(OUT / "v2_new_ids.nebo", entries_v2)
    ink_path = f"pages/{new_c}/ink.bink"

    # V3a: real ink, only delta block changed -> draw a vertical line (swap axes).
    print("V3a: real ink, delta block rewritten (geometry writer)")
    dx, dy, force = tmpl._split_block()
    ink_v3a = tmpl.with_deltas(dy, dx, force)  # swap dx<->dy => vertical line
    write_zip(OUT / "v3a_delta_only.nebo", {**entries_v2, ink_path: ink_v3a})

    # V3b: change stroke sample count N (shorter stroke, same horizontal shape).
    print("V3b: stroke count N changed (N-field / recog consistency)")
    n2 = tmpl.n1 // 2
    dx2 = dx[:n2]
    dy2 = dy[:n2]
    f2 = force[:n2]
    ink_v3b = tmpl.with_stroke_count(n2, dx2, dy2, f2)
    write_zip(OUT / "v3b_short_n.nebo", {**entries_v2, ink_path: ink_v3b})

    # V3c: V3a + recognition label text swapped (same length).
    print("V3c: recognition label text swapped (label validation)")
    ink_v3c = tmpl.with_label(b"ballpoint-3-2", ink_v3a)
    write_zip(OUT / "v3c_label_swap.nebo", {**entries_v2, ink_path: ink_v3c})

    print()
    print("Copy to device: cp samples/variants/*.nebo '/run/media/s/KOBOeReader/My Notebooks/'")
    print("Pass = appears in library and opens. First failing rung names the enforced field.")
    print("Expected on success: V3a renders a VERTICAL line; V3b a SHORTER line.")


if __name__ == "__main__":
    main()
