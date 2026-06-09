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

### Stroke coordinate data (bytes 213+)

#### Freedraw strokes (block-layout delta encoding) ✓

For a stroke with **N** samples:

```
N × i16-LE   X-delta values   (all X deltas, contiguous)
N × i16-LE   Y-delta values   (all Y deltas, contiguous)
N × u8       force values     (0–255; observed range 0–7)
```

Total: **N × 5 bytes** per stroke.

**Decoding**:

```
position = anchor  # float32 mm from per-page metadata / compact header
for each (dx, dy, force) in sample block:
    position.x += dx × 0.001  # 1 unit = 1 µm = 0.001 mm
    position.y += dy × 0.001
    emit Point(position.x, position.y, force)
```

The **anchor** is the pen-down (first) position of the stroke in mm.
Delta values are signed int16; negative ΔX = moving left, negative ΔY = moving up
(Y increases downward, origin at top-left of page).

**Quantization**: values are multiples of approximately 42–43 units
(= 127/3 ≈ 42.33 µm ≈ 0.5 × 25.4/300 mm ≈ half a pixel at 300 dpi).

#### Multi-stroke pages

When byte 173 (stroke count) > 1, each stroke after the first is preceded
by a **30-byte compact header**:

```
Offset  Size   Type      Content
+0      4      bytes     Unknown (? stroke ID or data size)
+4      2      bytes     Observed 0x0000
+6      4      f32-LE    Anchor X (mm)
+10     4      f32-LE    Anchor Y (mm)
+14     4      bytes     Session/event identifier
+18     2      bytes     Observed 0x0000
+20     2      u16-LE    Sample count Nₖ
+22     4      bytes     Observed 0x00000000
+26     2      i16-LE    First sample ΔX (also first entry in data block)
+28     2      i16-LE    First sample ΔY
```

Immediately after the 30-byte header: Nₖ × 5 bytes of coordinate data
using the same block-layout delta encoding as stroke 1.

### Recognition section

Follows all stroke data. Structure (observed, partially confirmed):

1. 7-byte header: `00 00 00 10 00 00 00` (purpose unknown)
2. Label `active-pen-input` (16 bytes)
3. Binary label entries: each = `u32-LE type, u32-LE flags, u32-LE name_len, <name>, …`
   - `ballpoint-1-0`
   - `LAYOUT_STROKES`
   - `INPUT`
   - `NON_TEXT_STROKES`
   - `DIAGRAM`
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

## Coordinate system

- Origin: **top-left** of page.
- X increases **rightward**.
- Y increases **downward**.
- Unit: **millimetres**.
- Page dimensions come from `meta.json` (`geometry.width/height` in pixels ÷ `dpi`).

For SVG rendering: use mm units directly, set `viewBox="0 0 W H"` in mm.
For raster: multiply by `dpi / 25.4` to get pixels.

---

## Known unknowns

- Exact structure of the BDOM node tree beyond page-ID extraction.
- Exact layout of the recognition section binary envelope.
- Meaning of bytes 176–188 in the per-page metadata block.
- Whether force values (observed 0–7) are quantized or if the u8 is only partially used.
- Channel definition field semantics for `range[0]` and `range[1]`.
- Contents of the 80-byte preamble.
- Highlight and lasso stroke encoding (not tested with simple samples).
- Multi-page documents with more than 2 content pages.
- Recognised-text strokes (typed/handwriting-converted text).
