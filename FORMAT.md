# Nebo Format Reference

Reverse-engineered specification for Kobo/MyScript `.nebo` notebook files,
derived from a corpus of single-page samples created on a Kobo Sage device
(iink SDK 2.0.6, format version 4.0).

Confidence markers: ✓ confirmed empirically, ? uncertain / inferred.

## Container

`.nebo` files are plain ZIP archives. Entry compression varies (STORE or DEFLATE).
No encryption or additional compression below the ZIP layer.

### Directory layout

```
meta.json                        document-level metadata (JSON)
rel.json                         page relationship graph (JSON)
index.bdom                       document-level BDOM (page order)
pages/<page-id>/
    meta.json                    page-level metadata (JSON, optional)
    page.bdom                    page-level BDOM (structure tree)
    ink.bink                     pen stroke data
    style.css                    page styling (optional)
```

Page IDs are 8-character lowercase-ASCII slugs (e.g. `vwlajnma`).

**Device-acceptance requirements (?)**: a `.nebo` written from scratch is rejected
by the Kobo unless it mirrors the full structure of a real file.  Every real
device file observed has, and a minimal hand-built file must include:
- `pages/<id>/meta.json` per page (`"pageHasContent": true`, `Type: "Raw Content"`,
  `iink-metadata.renderer.stroker.real-pressure-factor`).
- `pages/<id>/style.css` (≈20 KB, identical across samples).
- a **trailing blank page** (213-byte `ink.bink` + its own `page.bdom`/`meta.json`),
  with `index.bdom` and `rel.json` listing both pages.
- a content-page `page.bdom` larger than the blank's (extra subtree when the page
  has strokes).
- DEFLATE compression on entries (probably not load-bearing but matches real files).

The `scripts/make_variants.py` bisection ladder (V1 re-zip → V5 fully synthetic)
exists to pinpoint which of these the device actually enforces; see that script.

### `meta.json`

Top-level keys observed:

| Key | Observed value |
|-----|----------------|
| `format-version` | `"4.0"` |
| `Document_Version` | `"1.11"` |
| `Application` | `"iink"` |
| `Application_Version` | `"2.0.6"` |
| `iink-user-metadata.kobo.device` | `"cadmus"` (Kobo Elipsa) |
| `iink-user-metadata.kobo.dpi.x/y` | `300` |
| `iink-user-metadata.kobo.geometry.width/height` | `1440 / 1920` (pixels) |

Physical page size: `width_mm = width_px / dpi_x × 25.4`, similarly for height.
For Kobo Elipsa: **121.92 × 162.56 mm**.

### `rel.json`

OPC/EPUB-style relationship graph. Lists `pages` (id → version) and `objects`
(id → page → refCount). Not required for stroke rendering.

---

## BDOM — binary DOM

Used by `index.bdom` (document tree) and `pages/<id>/page.bdom` (page tree).

### Wire layout

```
Offset  Size  Field
0       4     Magic = "BDOM" (0x42 0x44 0x4f 0x4d)
4       2     Version u16-LE (observed: 2)
6       2     Unknown, observed 0x0000
8+      var   String table (see below)
var     var   Node tree (see below)
```

### String table

A sequence of length-prefixed UTF-8 strings terminated by byte `0xFF`:

```
loop:
  u32-LE length
  <length> UTF-8 bytes (string value)
until next byte == 0xFF
0xFF  end-of-table sentinel
```

Observed strings in `index.bdom`: `page`, `document`, `id`, `objects`,
`http://www.myscript.com/ns/myscript/document`, `title`, `pages`.

### Node tree

A binary tree structure. The node tree is partially reverse-engineered.
`0xFF` bytes serve as node/child terminators. String-table entries are
referenced by u32 index; page ID strings appear as raw length-prefixed
literals (u32(8) + 8 lowercase bytes).

**Page ID extraction (reliable heuristic)**: scan the node tree for the
byte pattern `08 00 00 00 [a-z]{8}`. Matches appear in document page order.

The formal Kaitai spec is in `specs/nebo_bdom.ksy`.

---

## BINK — binary ink

Used by `pages/<id>/ink.bink`.

### Overall layout

```
Offset   Size   Field
0        4      Magic = "BINK" (0x42 0x49 0x4e 0x4b)
4        14     Version / channel-count header (see below)
18       70     4 channel definitions (X, Y, F, T)
88       80     Fixed preamble (identical across all pages of a document)
168      45     Per-page metadata block (stroke count, first stroke info)
213      var    Stroke coordinate data
var      var    Recognition section (labels + JSON)
```

**Blank page detection**: if `len(data) <= 213` the page has no strokes.

### Header (bytes 4–17)

```
Offset  Size  Type    Value    Notes
4       2     u16-LE  0x0005   ? possibly version
6       4     u32-LE  0        unknown
10      1     u8      1        unknown
11      4     u32-LE  0        unknown
15      4     u32-LE  4        channel count (always 4)
```

### Channel definitions (bytes 18–87)

Four channels in fixed order: **X (mm)**, **Y (mm)**, **F (force, no unit)**,
**T (time, ms)**. Each channel definition:

```
u32-LE   name_length
<n>      name bytes (ASCII: "X", "Y", "F", "T")
2 bytes  type tag   (0x20 0x04 for X/Y/F; 0x20 0x02 for T)
2 bytes  flags      (? purpose unclear)
4 bytes  range[0]   (u32, 0 for F channel)
4 bytes  range[1]   (u32, 0 for F channel)
u32-LE   unit_length
<n>      unit bytes ("mm" for X/Y; "ms" for T; absent for F)
```

Channel definition sizes: **19 bytes** for X, Y, T; the F channel lacks a unit
string, giving a different size (partially confirmed ✓).

### Fixed preamble (bytes 88–167)

80 bytes, purpose unknown. Constant across all pages of the same document;
may encode session-level metadata or device state.

### Per-page metadata (bytes 168–212)

45 bytes. Key fields:

| Offset | Size | Type      | Content |
|--------|------|-----------|---------|
| 168    | 4    | u32-LE    | Block type? Observed 3 |
| 172    | 4    | bytes     | Flags; **byte 173 = stroke count** (u8, 1–N) |
| 176    | 12   | bytes     | Unknown (timestamps/session IDs?) |
| 188    | 4    | bytes     | Unknown u32 (observed 9 or 10) |
| 189    | 4    | f32-LE    | **Stroke 1 anchor X** (mm) — for freedraw strokes |
| 193    | 4    | f32-LE    | **Stroke 1 anchor Y** (mm) — for freedraw strokes |
| 197    | 4    | bytes     | Session/event identifier |
| 201    | 2    | bytes     | Observed 0x0000 |
| 203    | 2    | u16-LE    | **Stroke 1 sample count N₁** |
| 205    | 4    | bytes     | Observed 0x00000000 |
| 209    | 2    | i16-LE    | First sample ΔX of stroke 1 |
| 211    | 2    | i16-LE    | First sample ΔY of stroke 1 |

**Dot/text stroke detection**: if the u32 at bytes 193–196 is < 100, the page
holds a dot/text stroke (not a freedraw stroke). In that case:
- u32 at 193: count of float32 XY pairs
- Bytes 197+: count × (float32 X, float32 Y) in mm — absolute coordinates

**Mixed pages**: some complex pages begin with a dot stroke followed immediately by
compact-header freedraw strokes. After decoding the dot stroke, continue scanning
for compact headers starting at byte `197 + count × 8` rather than returning early.

**Early-header layout**: some captures skip the metadata-block first stroke
entirely and place the first stroke's compact `0x490c` header *inside* the
45-byte metadata block — observed header starts at bytes 187 and 203 (magic at
203/219), leaving NaN or garbage in the anchor/N fields above.  Detection, in
order:
1. If the magic sits exactly at byte 203 (header at 187) **and** the header's
   own fields validate (anchor at 193/197 in page bounds and not ~zero, N at
   207 plausible, data fits), it is an early header — the metadata fields are
   aliased garbage.  This matters because the aliasing can look plausible: the
   metadata N at 203 reads the magic itself as 0x0c49 = 3145, which passes
   range checks and would skip ~15 KB of real strokes.
2. Otherwise trust the metadata first stroke only if N > 0, the anchor is not
   NaN and not ~(0,0) (real strokes never start at the exact page origin), and
   `213 + N₁×5` stays inside the stroke region.
3. Otherwise begin the compact-header magic scan at byte 177 instead of 213.

### Stroke coordinate data (bytes 213+)

#### Freedraw strokes (block-layout delta encoding) ✓

For a stroke with **N** samples:

```
N × i16-LE   X-delta values   (all X deltas, contiguous)
N × i16-LE   Y-delta values   (all Y deltas, contiguous)
N × u8       force values     (0–255; see force scale below)
```

Total: **N × 5 bytes** per stroke.

**Force scale ✓**: per-point pen pressure, 0–255.  On current Kobo Sage exports
the distribution is bimodal: **~0** for pen hover/lift samples and a steady
drawing band around **78** (p10 77 / p90 81), with a negligible 255 tail (a few
pen-up artifact samples at stroke ends).  Used by the brush pressure model (see
Rendering).

**Decoding**:

```
position = anchor  # float32 mm from per-page metadata / compact header
for each (dx, dy, force) in sample block:
    position.x += dx × 0.002  # 1 unit = 2 µm = 0.002 mm
    position.y += dy × 0.002
    emit Point(position.x, position.y, force)
```

The **anchor** is the pen-down (first) position of the stroke in mm.
Delta values are signed int16; negative ΔX = moving left, negative ΔY = moving up
(Y increases downward, origin at top-left of page).

**Delta scale ✓**: 1 int16 unit = **0.002 mm** (2 µm). Originally measured as
0.001 mm but corrected against device GT exports — 0.002 raises stroke-widths
coverage 53%→75% and trolleytest 65%→81%. Do not change without re-running the
full test suite and the GT coverage harness.

#### Multi-stroke pages

Two compact header types share the `0x490c` magic marker.

##### Type-B header (delta-encoded, 30 bytes)

```
Offset  Size   Type      Content
+0      4      bytes     Unknown (? stroke ID or data size)
+4      2      bytes     Observed 0x0000
+6      4      f32-LE    Anchor X (mm)
+10     4      f32-LE    Anchor Y (mm)
+14     2      bytes     Session/event identifier (first 2 bytes)
+16     2      bytes     0x49 0x0c — type-B header magic marker ✓
+18     2      bytes     Observed 0x0000
+20     2      u16-LE    Sample count Nₖ
+22     4      bytes     Observed 0x00000000
+26     2      i16-LE    First sample ΔX (also first entry in data block)
+28     2      i16-LE    First sample ΔY
```

Immediately after the 30-byte header: Nₖ × 5 bytes of coordinate data
using the same block-layout delta encoding as stroke 1.

##### Type-F header (absolute float32, variable prefix)

A second stroke format uses the same `0x490c` magic but stores coordinates as
**absolute float32 XY pairs** instead of delta-encoded int16 values.  The magic
appears at a variable offset from the preceding chain break or stroke end (as few
as 6 bytes of prefix before the magic).  Structure relative to the magic position:

```
Offset from magic  Size   Type      Content
+0                 2      bytes     0x49 0x0c — magic marker
+2                 2      bytes     0x0000
+4                 4      u32-LE    Sample count Nₖ
+8                 Nₖ×8  float32   Nₖ × (X f32-LE, Y f32-LE) absolute pairs (mm)
```

No force or time values; no anchor.  Type-F strokes appear interleaved with
type-B strokes throughout the file and are distinguished by trying to decode the
bytes after the magic as absolute coordinates rather than as a type-B anchor.

**Type-F trailer ✓**: each type-F record is immediately followed by a trailer of
`Nₖ × u32` zero bytes, then `Nₖ × u32-LE` monotonically increasing timestamps
(milliseconds), then ~2 extra u32s, before the next record's prefix.  (Verified
in trolleytest: an F record with N=604 is followed by a 4844-byte trailer —
2420 zero bytes then ascending u32 ms values 117, 120, 124…)  Type-B records in
the same file carry no such trailer.  The decoder does not need to parse the
trailer — the magic-marker scan skips it — but it explains the "gaps" between
type-F stroke data regions.

**Detection heuristic**: when 0x490c is found at position P, first attempt
type-B (header at P−16).  If type-B is invalid (bad anchor, or P−16 < scan
position), attempt type-F: check P+2=0x0000, 1 ≤ u32(P+4) ≤ 10000, all
float32 pairs in P+8…data_end within −20…300mm.

**Reliable decoding for complex pages (many strokes):**

Byte 173 (`stroke count`) is **unreliable** for pages with more than ~10
strokes. Pages with 100–250 strokes have been observed where byte 173 is
wrong or encodes something else entirely. Per-page metadata for the first
stroke (ax at 189, ay at 193, n at 203) may also be garbage on complex
pages (zero/NaN anchors, inflated sample counts from corrupted metadata).

The robust approach is to **scan for compact headers using the magic marker**:

1. Locate the recognition-section boundary:
   `recog_start = data.find(b'\x00\x00\x00\x10\x00\x00\x00', 213)`
2. Decode first stroke from per-page metadata if n > 0 and anchor is not
   NaN; verify decoded points stay within ±300 mm (reject if corrupted).
3. Scan forward: `find(b'\x49\x0c', pos + 16)` gives `magic_idx`; candidate
   header starts at `magic_idx − 16`. Accept if:
   - anchor (ax, ay) is valid float, within −5…165 mm / −5…215 mm
   - at least one of |ax| > 0.5 or |ay| > 0.5 (rejects zero-filled regions)
   - 1 ≤ n ≤ 10000
   - header + 30 + n × 5 ≤ recog_start
4. On match: decode stroke, advance `pos` to end of stroke data.
   On no match: advance `pos` past the found magic bytes and retry.

Chain breaks (e.g. 12-byte `ff ff ff ff …` separators between stroke
groups) are handled automatically — the scan skips non-header bytes.

### Recognition section

Follows all stroke data. Structure (observed, partially confirmed):

1. 7-byte header: `00 00 00 10 00 00 00`, immediately followed by the 16-byte
   ASCII label `active-pen-input`.  The 7-byte prefix can appear by coincidence
   inside stroke force data; the full 23-byte prefix is unique and must be used
   as the boundary marker ✓.  The `00 00 00 10` is a big-endian length (16) for
   the `active-pen-input` key — the section is a key/value envelope.

   **Markers = distinct pen STYLES, not draw sessions ✓**: there is exactly one
   `active-pen-input` marker per *distinct* `(tool,width,color)` style used on the
   page — NOT one per draw session or time gap.  Verified by capture: two strokes
   in the same style produce **1** marker / **1** label whether drawn back-to-back,
   with a 5-second pause, or with the notebook closed and reopened between them.
   So a single style's marker covers *all* strokes drawn in that style.
   effectiveslop pages have 2–4 markers (2–4 styles); simple pages and trolleytest
   have 1.  The *first* marker bounds the stroke-data region; the rest appear later
   inside the recognition section.

2. Label `active-pen-input` (16 bytes, already consumed by the boundary marker)
3. Binary entries.  The section is a **uniform stream of entries** — the 23-byte
   "marker" itself is just an entry whose name is `active-pen-input`.  Entry
   grammar (cracked 2026-06-10 against four ground-truth captures):

   ```
   entry := count:u32-LE  tuple{count}  body

   tuple (16 bytes, canonical form):
     u32-LE  0x00000003   type tag
     u32-LE  first        node id, range start
     2 bytes 0x05 0xFF    typed-ref marker
     u16-LE  ref          checksum (see below)
     u32-LE  last         node id, range end (inclusive)

   body (named entry):
     u32-LE  0
     u32-LE  id2          class tag (0x0c style label, 0x67 tree, 0x64 text…)
     u32-LE  entry_id     increments across the section
     u32-LE  0
     u32-LE  name_len
     <name_len bytes>     ASCII name
   body (JSON payload):
     u32-LE  json_len     (non-zero)
     <json_len bytes>     JSON text (DWShape / DWTagId / DWLabel / .STYLE values)
   ```

   Rare variant tuples use other type/ref tags (e.g. `07 …` / `01 …`) but keep
   `first`/`last` at the same offsets.

   **Style → stroke partition ✓ (cracked)**: each distinct pen style emits one
   entry named `<tool>-<width_idx>-<color_idx>` whose tuples are **node-id
   ranges** listing exactly that style's strokes.  Node ids enumerate the page's
   recognition-tree nodes: stroke leaves get consecutive ids in draw order, but
   interleaved non-stroke nodes (text/diagram containers) leave gaps, and the
   base offset varies per page (0 on simple captures, 5 on one 9-stroke grid).
   The mapping is: take the union of all style entries' ranges — it covers the
   stroke ids exactly — sort it, and the k-th smallest id is the k-th decoded
   stroke.  Verified on: black/gray/black 3-stroke (non-contiguous ranges
   `[0,0],[2,2]` vs `[1,1]`), a 3x3 grid of black-brush/gray-brush/highlighter
   rows, alternating black/gray words (black = `[1..6],[14..19]`, gray =
   `[8..9],[11..12]`), and a 220-stroke slide whose 3 styles' ranges total
   exactly 220.

   `ref` is a per-range checksum: the **last** stroke's `point_count − 1`, plus 3
   for type-B strokes (the device counts 3 trailing pen-up samples that the
   decoder's footer-truncation drops; type-F strokes match exactly).  In the
   simplest file (1 stroke, N=182) every entry references `05 ff <181> = N−1`,
   which is why changing N without rebuilding the recognition section makes the
   device **reject the file** (see *Synthetic writing / validation*).

   The decoder (`_parse_style_partition` in `src/nebo/ink.py`) accepts the
   partition only when the range union covers every decoded stroke exactly and
   most checksums agree; otherwise it falls back to a 1:1 positional map
   (#labels == #strokes) and finally to a dominant-style heuristic with voted
   highlighter overrides.

   Observed tool types:
   | Tool | Description |
   |------|-------------|
   | `ballpoint` | Standard ballpoint pen |
   | `brush` | Brush / FeltPen style |
   | `highlighter` | Wide semi-transparent marker |
   | `calligraphic` | Calligraphic nib |
   | `fountain` | Fountain pen |

   Width index 0–4 maps to Extra Fine → Extra Bold (measured at 100-DPI device exports):

   | Tool | idx=0 | idx=1 | idx=2 | idx=3 | idx=4 |
   |------|-------|-------|-------|-------|-------|
   | ballpoint | 0.3 mm | 0.5 mm | 0.7 mm | 0.85 mm | 1.3 mm |
   | highlighter | 1.8 mm | 2.8 mm | 4.5 mm | 5.2 mm | 6.5 mm |

   Color index 0–4 is a grayscale palette on the Kobo Sage (e-ink device):
   | Index | RGB | Name |
   |-------|-----|------|
   | 0 | (0, 0, 0) | Black |
   | 1 | (82, 82, 82) | Dark gray |
   | 2 | (134, 134, 134) | Medium gray |
   | 3 | (178, 178, 178) | Light gray |
   | 4 | (218, 218, 218) | Very light gray |

   All pen types (including highlighter) share this palette ✓.  Transparency is not
   encoded in the label; highlighter strokes are opaque on the e-ink device.

   **Complex pages**: a page emits one style label per *distinct* style, so when
   one style covers many strokes there are far fewer labels than strokes.  The
   node-id-range partition above resolves these exactly.

   Other labels in the section (uppercase, no digit suffix) are document-level:
   `LAYOUT_STROKES`, `INPUT`, `NON_TEXT_STROKES`, `DIAGRAM`.
4. A size-prefixed JSON blob:
   ```json
   {
     "DWShape": "freedraw",
     "DWLimited": true,
     "DWContentFieldName": "1/Drawing",
     "DWBeautified": false,
     "DWContainedBy": -1,
     "DWTagId": 6
   }
   ```
5. Additional binary data (purpose unknown; includes back-references to stroke
   counts using N-1 as a u16 value).

---

## Synthetic writing / device validation

A device-bisection ladder (`scripts/make_variants.py`) copied to a Kobo Sage,
with "appears in library and opens, and renders ink" as the pass signal, gives:

| Rung | Change vs a real file | Result |
|------|-----------------------|--------|
| V1 | re-zip (DEFLATE, same entries) | ✓ lists, opens, renders |
| V2 | + all page IDs renamed | ✓ lists, opens, renders |
| V3a | + `ink.bink` delta block rewritten (same N, anchor, recog) | lists & opens but **renders nothing** |
| V3b | + stroke sample count **N** changed | **rejected** (does not list) |
| V3c | + recognition label text swapped (same length) | lists & opens but renders nothing (inherits V3a geometry) |

Conclusions:
- **The container and ID layers are writable** (V1/V2).
- **N is structurally validated**: the recognition section is saturated with the
  `N-1` back-reference, so changing N alone desyncs it and the file is rejected
  (V3b).  A synthetic stroke must rebuild the recognition section consistently.
- **Stroke geometry is coupled to recognition metadata**: rewriting the delta
  block while keeping the original recognition section yields a file that opens
  but draws no ink (V3a) — the device will not render strokes whose geometry
  disagrees with the recognition section's spatial metadata (bounding-box / index).
- `page.bdom` does **not** store stroke point geometry or N: its size is identical
  (4448 B) for a 116-point and a 397-point two-stroke page, and N never appears in
  it.  So geometry lives in `ink.bink`; the recognition section is the gate.

Net: writing a renderable synthetic stroke requires generating a **consistent
recognition section** (correct `N-1` references + geometry/bbox metadata), not
just patching `ink.bink` coordinates.  This is the next RE target for write
support, and the same section holds the unsolved style→stroke partition.

---

## Coordinate system

- Origin: **top-left** of page.
- X increases **rightward**.
- Y increases **downward**.
- Unit: **millimetres**.
- Page dimensions come from `meta.json` (`geometry.width/height` in pixels ÷ `dpi`).

For SVG rendering: use mm units directly, set `viewBox="0 0 W H"` in mm.
For raster: multiply by `dpi / 25.4` to get pixels.

---

## Rendering

`src/nebo/render/png.py` rasterizes pages to match device GT PNG exports
(2480×3307 px for a 121.92×162.56 mm page ≈ 20.34 px/mm).

- **ballpoint / fountain**: solid `draw.line(joint="curve")` with round caps.
- **highlighter / calligraphic**: tilted-ellipse stamp chains (45°).
- **brush**: round stamp chain with **per-point, force-modulated width** ✓.

**Brush pressure model ✓**: the per-point width is

```
frac = clamp(0.442 × force / 78, 0.15, 0.70)
width_mm = nominal_width_mm × frac
```

Calibrated from effectiveslop GT page 1: `brush-2-0` (nominal 2.0 mm) inks
18 px ≈ 0.885 mm at the steady drawing force ~78 → fraction 0.442.  The floor
keeps force-0 hover samples as thin connectors (never erasing the path); the
ceiling stops the rare 255-tail artifacts from blooming into full-width blobs.
Per-point stamps are cached at quantized diameters.

The synthetic generators (`gen_nebo.py`, `make_variants.py`) write strokes with
force 78 so round-tripped brush strokes render at the calibrated width.

`brush`/`calligraphic`/`fountain` width tables are still calibrated guesses;
only `ballpoint` and `highlighter` widths were GT-measured.

## Known unknowns

- Exact structure of the BDOM node tree beyond page-ID extraction.
- Exact layout of the recognition section binary envelope.
- Meaning of bytes 176–188 in the per-page metadata block.
- Force values: characterized as bimodal (~0 hover, ~78 drawing, 255 tail) on
  current Kobo Sage exports — see *Force scale* above.  Older/other-device samples
  reportedly showed a 0–7 range; the absolute scale may be device-dependent.
- Channel definition field semantics for `range[0]` and `range[1]`.
- Contents of the 80-byte preamble.
- Highlight and lasso stroke encoding (not tested with simple samples).
- Multi-page documents with more than 2 content pages.
- Recognised-text strokes (typed/handwriting-converted text).

## Metadata footer on complex-document strokes

On multi-stroke pages from complex documents (presentations, annotated slides)
each compact-header stroke carries an appended **6-sample footer** not present
in simple single-stroke pages:

- Samples **n−6 … n−4**: force = 0 (pen-up / lift-off), small deltas.
- Samples **n−3 … n−1**: large Δy values (≈ 19 000–21 000 units = 19–21 mm),
  variable force (first sample typically force = 128).

The Δy values are caused by force-byte values from adjacent stroke data being
mis-read as Y-delta bytes; they are not real pen movement.

**Decoding rule**: stop accumulating points at the first sample **after sample
0** where |Δx| > 10 000 units or |Δy| > 10 000 units.  Sample 0 is exempt
because per-page-metadata strokes legitimately use a zero anchor with a large
initial displacement to encode dot/tap positions.
