# nebotism

Convert [Kobo/MyScript](https://www.myscript.com/) `.nebo` notebook files to PNG
and SVG, without any cloud account or proprietary software. Useful for
converting notes transferred from a Kobo ebook reader without having to run the
excrutiatingly slow export on device.

## Status

Early / experimental. Tested against Kobo Sage notebooks (iink 2.0.6, format 4.0).
The format is reverse-engineered; see `FORMAT.md` for what is confirmed, uncertain, or
unknown. Renders all pen tools (ballpoint, fountain, brush with pressure, calligraphic
nib, highlighter) with per-stroke width/shade recovered from the recognition section.
Recognized text is not exported.

## Examples from my notes

Device PNG export (ground truth) on the left, `nebo convert --to png --rotate 90`
output on the right.

| Device export | nebotism |
| --- | --- |
| ![trolley test, device export](docs/examples/trolleytest-gt.png) | ![trolley test, nebotism render](docs/examples/trolleytest-nebotism.png) |
| ![effective slop p1, device export](docs/examples/effectiveslop-p1-gt.png) | ![effective slop p1, nebotism render](docs/examples/effectiveslop-p1-nebotism.png) |
| ![effective slop p3, device export](docs/examples/effectiveslop-p3-gt.png) | ![effective slop p3, nebotism render](docs/examples/effectiveslop-p3-nebotism.png) |

## Install

```sh
pip install git+https://github.com/hiinaspace/nebotism
# or with uv:
uv tool install git+https://github.com/hiinaspace/nebotism
```

Requires Python ≥ 3.11.

## Usage

### Convert to SVG or PNG

```sh
nebo convert "My notebook.nebo" --to svg
nebo convert "My notebook.nebo" --to png -o ./output/
nebo convert "My notebook.nebo" --to png --rotate 90   # notebook written in landscape
```

Multi-page notebooks produce one file per page: `My notebook-page1.svg`,
`My notebook-page2.svg`, etc. `--rotate` turns the output clockwise in 90°
increments (the file stores no orientation metadata, so landscape notebooks
need it). `--dpi` sets the PNG resolution (default ≈517, matching the
device's own PNG export).

#### SVG limitations

SVG strokes are plain constant-width round-cap paths. Pressure-modulated brush
width, the calligraphic nib angle, and stroke-end tapers are PNG-only. The
pressure-sweep sample (one brush stroke, pressed progressively harder), both ways:

|  |  |
| --- | --- |
| `--to png` | ![pressure sweep, png render](docs/examples/pressure-sweep-png.png) |
| `--to svg` | ![pressure sweep, svg render](docs/examples/pressure-sweep-svg.png) |

### Inspect a notebook

```sh
nebo inspect "My notebook.nebo"
nebo inspect "My notebook.nebo" --json
```

## Format documentation

[FORMAT.md](FORMAT.md) is the canonical human/agent-readable specification for the `.nebo`
container and its `BDOM`/`BINK` binary formats. It is intended to let implementers
write parsers in other languages without reading this Python source.


## Development

```sh
git clone https://github.com/hiinaspace/nebotism
cd nebotism
uv sync --dev
uv run pytest
```

Pre-commit hooks (ruff format+lint, ty typecheck):

```sh
uv run pre-commit install
```
