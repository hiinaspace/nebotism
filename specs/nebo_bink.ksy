meta:
  id: nebo_bink
  title: Kobo/MyScript .nebo BINK binary ink format
  file-extension: bink
  endian: le
  encoding: UTF-8
  license: MIT
  ks-version: "0.10"

doc: |
  BINK is the binary ink/stroke format used in Kobo/MyScript .nebo notebook files.
  Each page has a corresponding ink.bink file that stores all pen strokes for that page.

  High-level layout:
    Offset    Size    Field
    0         4       Magic "BINK"
    4         14      Version and channel-count header
    18        70      Four channel definitions (X mm, Y mm, F force, T time ms)
    88        80      Fixed preamble (identical across all pages of a document)
    168       45      Per-page metadata (stroke count, first stroke anchor and sample count)
    213       var     Stroke coordinate data (N_total × 5 bytes for freedraw strokes)
    var       var     Recognition section (labels, JSON metadata blob)

  Blank pages: exactly 213 bytes (header only, no stroke data).

  Stroke coordinate data encoding (freedraw strokes):
    Layout: block (not interleaved). For a stroke with N samples:
      - N × i16 LE: X-axis delta values
      - N × i16 LE: Y-axis delta values
      - N × u8:     force values (0-255, observed range 0-7 in test samples)

    All values are DELTAS from the preceding position. The initial position is the
    float32 anchor stored in the per-page metadata (bytes 189-196 for stroke 1,
    or compact header for subsequent strokes).

    Scale: 1 unit = 0.001 mm (1 micrometer per unit).

  Dot/text strokes (DWShape = "text"):
    These use float32 absolute XY pairs instead of int16 deltas.
    The u32 at bytes 193-196 holds the pair count (typically 4).
    Float32 XY pairs start at byte 197.
    Detection: if u32 at bytes 193-196 < 100, it is a dot/text stroke.

  Recognition section:
    Follows the coordinate data. Contains length-prefixed label strings
    (active-pen-input, ballpoint-1-0, LAYOUT_STROKES, INPUT, etc.),
    a size-prefixed JSON blob with DWShape/DWTagId metadata, and trailing
    binary data (purpose unknown).

seq:
  - id: magic
    contents: [0x42, 0x49, 0x4e, 0x4b]  # "BINK"
    doc: Magic identifier.

  - id: header
    type: file_header_t

  - id: channels
    type: channel_def_t
    repeat: expr
    repeat-expr: header.channel_count
    doc: Channel definitions (X, Y, F, T in that order).

  - id: preamble
    size: 80
    doc: |
      80-byte block of unknown purpose; identical across all pages of a document.
      Observed to be constant for a given device/app session. Offset 88-167.

  - id: page_metadata
    type: page_metadata_t
    doc: |
      45-byte per-page metadata block. Offset 168-212.
      Contains stroke count, first-stroke anchor, and first-stroke sample count.

  - id: strokes
    type: stroke_data_t
    if: page_metadata.stroke_count > 0
    doc: All stroke coordinate data and additional stroke headers.

  - id: recognition
    size-eos: true
    doc: |
      Recognition section: pen-input label, tool label, classification labels
      (LAYOUT_STROKES, INPUT, NON_TEXT_STROKES, DIAGRAM), and a trailing JSON
      blob containing DWShape, DWLimited, DWContentFieldName, DWTagId, etc.

types:
  file_header_t:
    seq:
      - id: unknown_0
        type: u2
        doc: Observed 0x0005. Purpose unknown; possibly version.
      - id: unknown_1
        type: u4
        doc: Observed 0x00000000. Purpose unknown.
      - id: unknown_2
        type: u1
        doc: Observed 0x01. Purpose unknown.
      - id: unknown_3
        type: u4
        doc: Observed 0x00000000. Purpose unknown.
      - id: channel_count
        type: u4
        doc: Number of channel definitions that follow (always 4 in observed files).

  channel_def_t:
    doc: |
      One channel definition. The wire format includes name length, name bytes, a
      2-byte type tag, 2 flag bytes, two u32 range/precision fields (0 for F channel),
      a u32 unit string length, and the unit bytes. Total size varies: 19 bytes for
      channels with a 2-byte unit (X=mm, Y=mm, T=ms) and 17 bytes for channels with
      no unit (F force). Exact layout of the flag and range fields is partially
      unconfirmed; see FORMAT.md.
    seq:
      - id: name_length
        type: u4
      - id: name
        type: str
        size: name_length
        doc: Channel name ("X", "Y", "F", or "T").
      - id: type_tag
        size: 2
        doc: |
          2-byte type code. Observed: 0x20 0x04 for X, Y, F channels;
          0x20 0x02 for T (time) channel.
      - id: flags
        size: 2
        doc: 2 bytes of flags/attributes, purpose uncertain.
      - id: range_fields
        size: 8
        doc: |
          Two u32 range/precision values. Both are 0 for the F channel.
          For X, Y, T channels the first is 1 and second is something.
          Exact semantics unconfirmed.
      - id: unit_length
        type: u4
      - id: unit
        type: str
        size: unit_length
        if: unit_length > 0
        doc: Unit string ("mm" for X/Y, "ms" for T, absent for F).

  page_metadata_t:
    doc: |
      45-byte block starting at offset 168. Contains page-level and first-stroke
      metadata. Offsets here are relative to the start of this block.
    seq:
      - id: type_tag
        type: u4
        doc: Observed 0x00000003. Purpose unknown; possibly a block type identifier.
      - id: flags
        size: 4
        doc: |
          4 bytes; byte at relative offset 5 (absolute offset 173) = stroke count
          (1 for single-stroke pages, 2+ for multi-stroke). Remaining bytes observed 0.
      - id: unknown_a
        size: 12
        doc: 12 bytes of unknown purpose (includes timestamps or session IDs).
      - id: unknown_b
        size: 4
        doc: 4 bytes; u32 observed to be 9 or 10 across samples. Unknown purpose.
      - id: padding_a
        type: u1
        doc: Observed 0x00.
      - id: stroke1_anchor_x
        type: f4
        doc: |
          Float32 X anchor of the first stroke in millimetres (pen-down position).
          For dot/text strokes this field holds a small integer and is not an mm value.
      - id: stroke1_anchor_y
        type: f4
        doc: Float32 Y anchor of the first stroke in millimetres.
      - id: session_id
        type: u4
        doc: Possibly a session/event identifier; varies per stroke.
      - id: padding_b
        size: 2
        doc: Observed 0x00 0x00.
      - id: stroke1_sample_count
        type: u2
        doc: |
          Number of samples (points) in the first stroke.
          Multiply by 5 to get the byte length of stroke 1's coordinate data.
      - id: padding_c
        size: 4
        doc: Observed 0x00000000.
      - id: stroke1_first_sample
        size: 4
        doc: |
          First sample of stroke 1 as two i16 LE values (dx, dy).
          These are also present at the start of the stroke coordinate block.

    instances:
      stroke_count:
        value: flags[1]
        doc: Number of strokes on this page (byte at absolute offset 173).

  stroke_data_t:
    doc: |
      All stroke coordinate data for the page. Stroke 1's data comes first,
      followed by a 30-byte compact header + data block for each additional stroke.
    seq:
      - id: stroke1
        type: freedraw_data_t(_parent.page_metadata.stroke1_sample_count)
        doc: First stroke coordinate data.

      - id: extra_strokes
        type: extra_stroke_t
        repeat: expr
        repeat-expr: _parent.page_metadata.stroke_count - 1
        doc: Additional strokes (each prefixed by a 30-byte compact header).

  freedraw_data_t(n):
    params:
      - id: n
        type: u2
    doc: |
      Block-layout delta-encoded stroke coordinate data for N samples.
      All three channels are stored in contiguous blocks (not interleaved).
    seq:
      - id: x_deltas
        type: s2
        repeat: expr
        repeat-expr: n
        doc: N i16 LE X-axis deltas. Cumulative sum from anchor_x × 0.001 = X in mm.
      - id: y_deltas
        type: s2
        repeat: expr
        repeat-expr: n
        doc: N i16 LE Y-axis deltas. Cumulative sum from anchor_y × 0.001 = Y in mm.
      - id: force
        type: u1
        repeat: expr
        repeat-expr: n
        doc: N u8 force values (pen pressure, observed range 0-7 in test samples).

  extra_stroke_t:
    doc: A 30-byte compact stroke header followed by coordinate data.
    seq:
      - id: unknown_0
        type: u4
        doc: Unknown 4-byte field (possibly stroke data size or stroke ID).
      - id: padding
        size: 2
        doc: Observed 0x00 0x00.
      - id: anchor_x
        type: f4
        doc: Float32 X anchor of this stroke in millimetres.
      - id: anchor_y
        type: f4
        doc: Float32 Y anchor of this stroke in millimetres.
      - id: session_id
        type: u4
        doc: Session/event identifier.
      - id: padding_b
        size: 2
        doc: Observed 0x00 0x00.
      - id: sample_count
        type: u2
        doc: Number of samples in this stroke.
      - id: padding_c
        size: 4
        doc: Observed 0x00000000.
      - id: first_sample
        size: 4
        doc: First sample (i16 dx, i16 dy) — also the first entry in the data block.
      - id: data
        type: freedraw_data_t(sample_count)
        doc: Stroke coordinate data.
