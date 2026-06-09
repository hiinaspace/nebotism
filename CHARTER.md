# Kobo `.nebo` Reverse Engineering Charter

## Project Goal

Build open tooling to inspect, parse, and eventually convert Kobo/MyScript `.nebo` notebook files into open formats such as SVG, PNG, PDF, JSON, or JIIX-like intermediate data.

The motivating use case is Kobo Sage / Elipsa-class handwritten notebooks. Kobo’s built-in notebook export is slow on-device, especially for image/PDF output. The project should make it possible to copy raw `.nebo` files off the Kobo and perform conversion on a faster computer.

The first milestone is not perfect handwriting recognition or full Nebo compatibility. The first useful milestone is:

```text
Kobo .nebo file -> extracted page/stroke data -> viewable SVG or PNG/PDF
```

## Background

Kobo Sage, Elipsa, Libra Colour, and related devices support stylus input and official handwritten notebooks. These notebooks are stored as `.nebo` files. The format appears to be derived from MyScript/Nebo / Interactive Ink (`iink`) technology.

Public breadcrumbs suggest:

* `.nebo` files are ZIP-like containers.
* They contain package-level metadata such as `meta.json`.
* They may contain document/page structure files such as `index.xml`, `index.bdom`, `page.xml`, or `page.bdom`.
* They contain per-page ink payloads such as `ink.jink` or `ink.bink`.
* Metadata may mention `Application: iink`, `Document_Version`, Kobo device geometry, DPI, and Linux/Kobo environment details.
* MyScript’s public interchange/export format is JIIX, but `.nebo` itself is not simply documented as JIIX.
* Kobo-created `.nebo` files may be importable by MyScript/Nebo apps, but round-tripping from Nebo back to Kobo may not work reliably.

The project should treat `.nebo` as a container format first, then reverse-engineer or bridge the inner ink/page payloads.

## Non-Goals

At least initially, this project is not trying to:

* Implement handwriting recognition.
* Reimplement the full Nebo editor.
* Guarantee round-trip editing back into Kobo.
* Support every Nebo file ever created.
* Parse proprietary MyScript data perfectly from day one.
* Replace KOReader or build an on-device notebook app.

The first target is read-only extraction/conversion for Kobo-created notebooks.

## Target Devices / Corpus

Primary target:

* Kobo Sage notebooks created with the official Kobo notebook app.

Secondary targets:

* Kobo Elipsa / Elipsa 2E.
* Kobo Libra Colour.
* Tolino Vision Color or other MyScript/iink-based e-readers, if their notebook files are structurally similar.
* MyScript Notes / Nebo-created `.nebo` files, for comparison only.

## Repository Structure

Suggested initial layout:

```text
.
├── CHARTER.md
├── README.md
├── docs/
│   ├── format-notes.md
│   ├── corpus.md
│   ├── reverse-engineering-log.md
│   └── legal-notes.md
├── samples/
│   ├── README.md
│   └── .gitkeep
├── tools/
│   ├── inspect-nebo/
│   ├── dump-tree/
│   ├── diff-samples/
│   └── probe-payload/
├── src/
│   └── nebo/
│       ├── container/
│       ├── metadata/
│       ├── ink/
│       ├── render/
│       └── export/
└── tests/
    ├── fixtures/
    └── snapshots/
```

Do not commit personal notebooks by default. Samples should be tiny synthetic notebooks intentionally created for reverse engineering.

## Sample Corpus Plan

Create a controlled corpus on the Kobo with one feature changed at a time.

Suggested notebooks:

1. `blank.nebo`

   * One blank page.

2. `one-dot.nebo`

   * One page, one stylus tap/dot.

3. `one-horizontal-line.nebo`

   * One page, one straight horizontal stroke.

4. `one-vertical-line.nebo`

   * One page, one straight vertical stroke.

5. `diagonal-line.nebo`

   * One page, one diagonal stroke.

6. `pressure-light-heavy.nebo`

   * Two or more strokes with visibly different pressure.

7. `two-strokes.nebo`

   * Two separate strokes on one page.

8. `two-pages.nebo`

   * Same simple mark on page 1 and page 2.

9. `eraser-edit.nebo`

   * Draw a stroke, erase part of it.

10. `lasso-moved-stroke.nebo`

    * Draw a stroke, move it if Kobo supports this operation.

11. `basic-notebook-text.nebo`

    * Basic notebook with simple handwritten letters.

12. `advanced-notebook-text.nebo`

    * Advanced notebook with recognized handwriting/text, if available.

13. `shape-recognition.nebo`

    * Draw a line/box/circle and let Kobo recognize it, if supported.

For each sample, record:

```text
Device model:
Firmware version:
Notebook type: basic / advanced / unknown
Stylus used:
Page size:
Orientation:
Creation date:
Exact actions performed:
Expected visible result:
Exported reference PNG/PDF, if available:
```

## Inspection Pipeline

First tool: `inspect-nebo`.

Input:

```bash
inspect-nebo sample.nebo
```

Output:

```text
Container: zip-like / unknown
Files:
  meta.json
  rel.json
  index.bdom
  style.css
  pages/<id>/meta.json
  pages/<id>/page.bdom
  pages/<id>/ink.bink

Metadata:
  format-version: ...
  Document_Version: ...
  Application: ...
  Application_Version: ...
  Device: ...
  DPI: ...
  Page geometry: ...
```

The tool should:

* Detect whether the file is a ZIP archive.
* List all entries.
* Pretty-print JSON files.
* Extract XML files.
* Identify unknown binary payloads.
* Compute hashes and sizes.
* Optionally dump a normalized tree for diffing.

Example:

```bash
inspect-nebo samples/one-dot.nebo --out out/one-dot/
```

## Reverse Engineering Method

Use differential analysis.

For every pair of samples:

```bash
diff-samples blank.nebo one-dot.nebo
diff-samples one-horizontal-line.nebo diagonal-line.nebo
diff-samples one-horizontal-line.nebo pressure-light-heavy.nebo
```

Look for:

* Which files change.
* Whether page IDs are stable or generated.
* Whether stroke count is represented in metadata.
* Whether coordinates appear as obvious integers/floats.
* Whether pressure values appear.
* Whether binary files are compressed.
* Whether payloads contain magic headers, protobuf-like varints, JSON fragments, SQLite pages, CBOR, MessagePack, FlatBuffers, or custom binary data.

Probe commands worth wrapping:

```bash
file payload
strings payload
xxd payload | less
binwalk payload
sqlite3 payload .tables
protoc --decode_raw < payload
python -m json.tool payload
```

Compression probes:

* zlib
* gzip
* raw deflate
* brotli
* lz4
* zstd

Binary encoding probes:

* protobuf
* CBOR
* MessagePack
* FlatBuffers
* Cap’n Proto
* SQLite
* custom chunked format

## Core Data Model

Even before the binary format is fully known, define an internal open stroke model.

Example:

```json
{
  "document": {
    "pages": [
      {
        "id": "page-id",
        "width": 1404,
        "height": 1872,
        "dpi": 227,
        "background": "blank",
        "strokes": [
          {
            "id": "stroke-id",
            "tool": "pen",
            "color": "#000000",
            "width": 1.5,
            "points": [
              {
                "x": 100.0,
                "y": 200.0,
                "pressure": 0.42,
                "time": 0.0
              }
            ]
          }
        ]
      }
    ]
  }
}
```

This model should be independent of Kobo/MyScript internals.

Initial renderer targets:

* SVG polyline/path output.
* PNG raster output.
* Multi-page PDF output.

## Possible Implementation Languages

Good options:

### Python

Pros:

* Fast reverse-engineering iteration.
* Good ZIP/JSON/XML/binary tooling.
* Easy image/PDF/SVG generation.
* Good for corpus diff scripts.

Useful libraries:

* `construct`
* `kaitaistruct`
* `Pillow`
* `cairo`
* `svgwrite`
* `reportlab`
* `protobuf`
* `cbor2`
* `msgpack`
* `zstandard`
* `lz4`

### Rust

Pros:

* Good for robust CLI tooling.
* Good binary parsing.
* Easy to ship static binaries.
* Nice long-term fit once format knowledge stabilizes.

Useful crates:

* `zip`
* `serde`
* `serde_json`
* `quick-xml`
* `nom`
* `binrw`
* `image`
* `resvg`
* `printpdf`
* `clap`
* `tracing`

Suggested approach:

* Start in Python for exploration.
* Move stable parsers/renderers to Rust later if desired.

## MyScript SDK Bridge Track

A parallel pragmatic track is to test whether the MyScript iink SDK can open Kobo-created `.nebo` packages and export a documented/open format.

Potential bridge:

```text
Kobo .nebo -> MyScript SDK import -> JIIX/SVG/PDF/PNG export
```

If this works, the project can support two modes:

1. `native`

   * Open-source parser for known Kobo package/payload structures.

2. `sdk-bridge`

   * Optional proprietary SDK-based converter for users who can install/use MyScript SDK components.

The SDK bridge should be optional and clearly separated from the open parser.

Do not make the core project depend on proprietary components.

## CLI Milestones

### Milestone 0: Container Inspector

```bash
nebo-inspect notebook.nebo
```

Features:

* Detect archive/container type.
* List internal files.
* Pretty-print metadata.
* Extract files.
* Emit normalized JSON report.

### Milestone 1: Corpus Diff Tool

```bash
nebo-diff blank.nebo one-dot.nebo
```

Features:

* Compare archive trees.
* Compare JSON/XML semantically.
* Compare binary payload sizes/hashes.
* Show added/removed/changed files.
* Generate hexdump diffs for small payloads.

### Milestone 2: Payload Classifier

```bash
nebo-probe pages/*/ink.bink
```

Features:

* Detect compression.
* Detect obvious binary schemas.
* Extract candidate floats/ints.
* Extract candidate coordinate sequences.
* Plot candidate point clouds.

### Milestone 3: Minimal Stroke Extraction

```bash
nebo-convert one-horizontal-line.nebo --to svg
```

Features:

* Parse enough of one-page simple-stroke samples to extract coordinates.
* Render strokes to SVG.
* Preserve page dimensions.

### Milestone 4: Batch Export

```bash
nebo-convert notebook.nebo --to pdf --out notebook.pdf
nebo-convert notebook.nebo --to png --out pages/
```

Features:

* Multiple pages.
* Basic pen strokes.
* Pressure-to-width approximation.
* Page backgrounds if known.

### Milestone 5: Broader Feature Support

Potential support:

* Eraser edits.
* Highlighter strokes.
* Colors.
* Shape objects.
* Recognized text objects.
* Advanced notebooks.
* Embedded images, if present.
* Layer/order semantics.
* Export to JIIX-like JSON.

## Renderer Notes

Stroke rendering should initially optimize for “looks close enough,” not perfect reproduction.

Important concerns:

* Kobo page coordinate space.
* Rotation/orientation.
* DPI and physical page dimensions.
* Pressure mapping.
* Stroke smoothing.
* Line caps and joins.
* Partial erased strokes.
* Background templates.
* Multi-page ordering.

SVG is the best first render target because it is inspectable and diffable.

PNG/PDF can be built from SVG or directly from the internal stroke model.

## File Format Notes to Investigate

Known/suspected entries:

```text
meta.json
rel.json
index.xml
index.bdom
style.css
pages/<page-id>/meta.json
pages/<page-id>/page.xml
pages/<page-id>/page.bdom
pages/<page-id>/style.css
pages/<page-id>/ink.jink
pages/<page-id>/ink.bink
```

Questions:

* Is `.nebo` always ZIP?
* Are `.jink` files plaintext JSON?
* Are `.bink` files compressed?
* Are `.bink` files protobuf-like?
* Are coordinates absolute, delta-encoded, quantized, or transformed?
* Are pressure/time values stored?
* Does `page.bdom` reference `ink.bink`, or vice versa?
* Is `rel.json` a relationship graph like EPUB/OPC?
* Does `index.bdom` define page order?
* Are page IDs stable UUIDs?
* Are stroke IDs stable?
* Are edits represented destructively or as operation history?
* Are erased strokes deleted or masked?
* Are recognized text and raw ink both preserved?
* Do basic and advanced notebooks use the same structure?

## Legal / Ethical Notes

This project should focus on interoperability with user-owned notebook files.

Guidelines:

* Do not distribute Kobo firmware files.
* Do not distribute proprietary MyScript binaries.
* Do not include copyrighted personal notebooks as fixtures.
* Prefer synthetic test notebooks.
* Document findings without copying proprietary code.
* Keep any optional SDK integration separate from the open parser.
* Make it clear when behavior is based on observation rather than official documentation.

## Suggested README Summary

Short project description:

```text
Open tools for inspecting and converting Kobo/MyScript `.nebo` notebook files.

The goal is to let Kobo users copy raw notebook files from their e-reader and convert them on a normal computer to SVG, PNG, PDF, or open JSON-like stroke data. Early versions focus on Kobo-created handwritten notebooks and simple stroke extraction.
```

## Open Questions

* Can the public MyScript SDK import Kobo-created `.nebo` files directly?
* Does Kobo use standard MyScript content packages or a modified subset?
* Is `ink.jink` a JSON representation of ink?
* Is `ink.bink` a binary equivalent of JIIX/JINK?
* Is `bdom` a binary DOM format with recoverable schema?
* Are there version differences between Kobo Sage, Elipsa, Libra Colour, and Tolino notebooks?
* Can advanced notebooks be rendered without handwriting recognition?
* Can a converter preserve enough information to later round-trip edits?
* Is there a clean path from `.nebo` to JIIX?

## Immediate Next Steps

1. Create a minimal sample corpus on a Kobo device.
2. Write `nebo-inspect` to unzip/list/pretty-print files.
3. Generate normalized trees for each sample.
4. Diff `blank` vs `one-dot` vs `one-line`.
5. Identify the true stroke payload file.
6. Probe compression and serialization of `ink.bink` / `ink.jink`.
7. Render the first extracted stroke as SVG.
8. Document all observed format facts in `docs/format-notes.md`.

## Success Criteria

The project is useful once it can do at least this:

```bash
nebo-convert notebook.nebo --to pdf --out notebook.pdf
```

with acceptable visual fidelity for basic handwritten Kobo notebooks, without needing to perform slow exports on the Kobo itself.

The project is successful as a reverse-engineering reference once it can also provide:

```bash
nebo-inspect notebook.nebo --json
```

with a stable, documented intermediate representation of pages, metadata, and strokes.
