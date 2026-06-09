# nebotism

Open tools for inspecting and converting [Kobo/MyScript](https://www.myscript.com/)
`.nebo` notebook files. Currently supports SVG export of pen strokes.

## Status

Early / experimental. Tested against Kobo Sage notebooks (iink 2.0.6, format 4.0).
The format is reverse-engineered; see `FORMAT.md` for what is confirmed, uncertain, or
unknown. Currently renders freedraw (pen) strokes and dot strokes; highlighter
and recognised text are not yet decoded.

## Install

```sh
pip install git+https://github.com/hiina/nebotism
# or with uv:
uv tool install git+https://github.com/hiina/nebotism
```

Requires Python ≥ 3.11.

## Usage

### Inspect a notebook

```sh
nebo inspect "My notebook.nebo"
nebo inspect "My notebook.nebo" --json
```

### Convert to SVG

```sh
nebo convert "My notebook.nebo" --to svg
nebo convert "My notebook.nebo" --to svg -o ./output/
```

Multi-page notebooks produce one SVG per page: `My notebook-page1.svg`,
`My notebook-page2.svg`, etc.

## Format documentation

`FORMAT.md` is the canonical human/agent-readable specification for the `.nebo`
container and its `BDOM`/`BINK` binary formats. It is intended to let implementers
write parsers in other languages without reading this Python source.

Kaitai Struct specs (`.ksy`) for both formats are in `specs/`. These are executable
subsets of `FORMAT.md` useful as cross-language parser generators.

## Development

```sh
git clone https://github.com/hiina/nebotism
cd nebotism
uv sync --dev
uv run pytest
```

Pre-commit hooks (ruff format+lint, ty typecheck):

```sh
uv run pre-commit install
```
