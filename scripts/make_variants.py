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

# Full-page diagonal template (bbox spans nearly the whole page), used by V4.
_DIAG_SOURCE = Path("samples/one diagonal.nebo")
_DIAG_CONTENT_PID = "scvzqwga"
_DIAG_BLANK_PID = "bvwblkfd"

_RECOG_MARKER = b"\x00\x00\x00\x10\x00\x00\x00active-pen-input"

# Per-page metadata field offsets, relative to the start of the 45-byte block
# at file offset 168 (i.e. file_offset - 168).
_META_ANCHOR_X = 189 - 168
_META_ANCHOR_Y = 193 - 168
_META_N = 203 - 168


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
    def with_deltas(
        self,
        dx: list[int],
        dy: list[int],
        force: list[int],
        anchor: tuple[float, float] | None = None,
    ) -> bytes:
        """Replace only the delta block; keep metadata 176-212 verbatim.

        NOTE: bytes 209/211 (DX0/DY0) are NOT the first-sample deltas — in the real
        template DY0=85 while data dy[0]=42 — so they must be preserved untouched.
        The float32 pen-down anchor at 189/193 IS real and may be repointed when the
        stroke is relocated.
        """
        assert len(dx) == len(dy) == len(force) == self.n1
        meta = bytearray(self.meta)
        if anchor is not None:
            struct.pack_into("<f", meta, _META_ANCHOR_X, anchor[0])
            struct.pack_into("<f", meta, _META_ANCHOR_Y, anchor[1])
        return self.header + bytes(meta) + self._pack_block(dx, dy, force) + self.recog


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

    dx, dy, force = tmpl._split_block()

    # Self-check: feeding the original deltas back must reproduce the template
    # ink byte-for-byte (proves the writer corrupts nothing).
    assert tmpl.with_deltas(dx, dy, force) == tmpl.raw, "reassembly is not byte-identical!"
    print("reassembly self-check: byte-identical ✓")
    print()

    print("Generating bisection ladder in samples/variants/")
    print()

    # V1: byte-identical re-zip (DEFLATE)
    print("V1: re-zip of source (container writing)")
    write_zip(OUT / "v1_rezip.nebo", entries)

    # V2: new page IDs
    print("V2: new page IDs (ID substitution)")
    new_c, new_b = _random_pid(1), _random_pid(2)
    entries_v2 = _rename_pids(entries, _SRC_CONTENT_PID, _SRC_BLANK_PID, new_c, new_b)
    write_zip(OUT / "v2_new_ids.nebo", entries_v2)
    ink_path = f"pages/{new_c}/ink.bink"

    n = tmpl.n1
    scale = 0.002

    # V3a: delta block rewritten -> vertical line (axis swap). Same anchor/N/recog,
    # metadata now PRESERVED (fixes the earlier byte-211 corruption). Out-of-bbox.
    print("V3a: vertical line (geometry rewrite, out of original bbox)")
    ink_v3a = tmpl.with_deltas(dy, dx, force)
    write_zip(OUT / "v3a_vertical.nebo", {**entries_v2, ink_path: ink_v3a})

    # V3e: original geometry with ONE delta nudged by +1 unit (2 µm). Visually the
    # same line, same bbox. Renders => no content hash on ink.bink; blank => hash.
    print("V3e: +1-unit perturbation (content-hash probe)")
    dxe = list(dx)
    dxe[n // 2] += 1
    ink_v3e = tmpl.with_deltas(dxe, dy, force)
    write_zip(OUT / "v3e_perturb1.nebo", {**entries_v2, ink_path: ink_v3e})

    # V3f: the SAME stroke re-encoded backwards (identical pixels, different anchor +
    # deltas). Renders => device re-derives from points; blank => encoding/anchor is
    # validated against recog. Reversed-decode: d'[0]=0, d'[i]=-d[n-i], anchor'=last pt.
    print("V3f: same stroke re-encoded reversed (in-bbox, new anchor/deltas)")
    rev_dx = [0] + [-dx[n - i] for i in range(1, n)]
    rev_dy = [0] + [-dy[n - i] for i in range(1, n)]
    rev_f = list(reversed(force))
    anchor2 = (tmpl.anchor[0] + sum(dx) * scale, tmpl.anchor[1] + sum(dy) * scale)
    ink_v3f = tmpl.with_deltas(rev_dx, rev_dy, rev_f, anchor=anchor2)
    write_zip(OUT / "v3f_reversed.nebo", {**entries_v2, ink_path: ink_v3f})

    # Verify V3f decodes to the reverse of the original points.
    from nebo.ink import decode_ink

    orig_pts = decode_ink(tmpl.raw)[0].points
    rev_pts = decode_ink(ink_v3f)[0].points
    dxmm = max(abs(orig_pts[0].x - rev_pts[-1].x), abs(orig_pts[-1].x - rev_pts[0].x))
    print(f"  V3f endpoint match vs reversed original: {dxmm:.3f} mm off")

    # --- V4: containment test on a full-page diagonal template ---------------
    # The geometry gate is page.bdom's bounding box (recog carries only N-1).  The
    # diagonal template spans nearly the whole page (x[6,111] y[14,153]); V4a keeps
    # N, anchor and page.bdom but scales the stroke to HALF size about the anchor,
    # so its bbox is strictly *inside* the template's.  If V4a renders, arbitrary
    # in-bbox strokes are writable (real, if constrained, write support).
    print("V4a: half-scale diagonal inside the template bbox (containment test)")
    with zipfile.ZipFile(_DIAG_SOURCE) as dz:
        dentries = {i.filename: dz.read(i.filename) for i in dz.infolist()}
    dtmpl = InkTemplate(dentries[f"pages/{_DIAG_CONTENT_PID}/ink.bink"])
    ddx, ddy, dforce = dtmpl._split_block()
    half_dx = [v // 2 for v in ddx]
    half_dy = [v // 2 for v in ddy]
    ink_v4a = dtmpl.with_deltas(half_dx, half_dy, dforce)  # anchor preserved
    dnc, dnb = _random_pid(3), _random_pid(4)
    dentries_v2 = _rename_pids(dentries, _DIAG_CONTENT_PID, _DIAG_BLANK_PID, dnc, dnb)
    dink_path = f"pages/{dnc}/ink.bink"
    write_zip(OUT / "v4a_half_diag.nebo", {**dentries_v2, dink_path: ink_v4a})

    print()
    print("Copy to device: cp samples/variants/*.nebo '/run/media/s/KOBOeReader/My Notebooks/'")
    print("Pass = lists, opens, and RENDERS ink. Open questions for this batch:")
    print("  V4a renders -> page.bdom bbox is a CONTAINMENT gate; in-bbox strokes writable.")
    print("  V4a blank   -> bbox must MATCH the stroke; page.bdom geometry needs regen.")


if __name__ == "__main__":
    main()
