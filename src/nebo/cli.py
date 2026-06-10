"""Command-line interface: nebo inspect / nebo convert."""

from __future__ import annotations

import json
import os
import sys
import zipfile

import click
from PIL import Image

from nebo.bdom import parse_page_ids
from nebo.container import load_document
from nebo.metadata import parse_geometry, parse_meta_json
from nebo.render.png import GT_PX_PER_MM, page_to_png
from nebo.render.svg import page_to_svg


@click.group()
def cli() -> None:
    """Open tools for Kobo/MyScript .nebo notebooks."""


@cli.command()
@click.argument("path", type=click.Path(exists=True))
@click.option("--json", "as_json", is_flag=True, help="Emit normalized JSON report.")
def inspect(path: str, as_json: bool) -> None:
    """Inspect a .nebo file: list entries, metadata, pages."""
    with zipfile.ZipFile(path) as z:
        geo = parse_geometry(z)
        meta = parse_meta_json(z)
        page_ids = parse_page_ids(z.read("index.bdom"))
        entries = z.namelist()

    if as_json:
        report = {
            "path": path,
            "geometry": {
                "width_px": geo.width_px,
                "height_px": geo.height_px,
                "dpi_x": geo.dpi_x,
                "dpi_y": geo.dpi_y,
                "width_mm": round(geo.width_mm, 3),
                "height_mm": round(geo.height_mm, 3),
            },
            "application": meta.get("Application"),
            "application_version": meta.get("Application_Version"),
            "device": meta.get("iink-user-metadata", {}).get("kobo", {}).get("device"),
            "page_ids": page_ids,
            "entries": entries,
        }
        click.echo(json.dumps(report, indent=2))
        return

    click.echo(f"File:    {path}")
    click.echo(
        f"Device:  {meta.get('iink-user-metadata', {}).get('kobo', {}).get('device')} "
        f"({geo.width_px}×{geo.height_px}px @ {geo.dpi_x}dpi)"
    )
    click.echo(f"Page:    {geo.width_mm:.1f}×{geo.height_mm:.1f}mm")
    click.echo(f"App:     {meta.get('Application')} {meta.get('Application_Version')}")
    click.echo(f"Pages:   {page_ids}")
    click.echo("Entries:")
    for e in entries:
        click.echo(f"  {e}")


# PIL's Transpose.ROTATE_* constants are counter-clockwise.
_PNG_ROTATE = {
    90: Image.Transpose.ROTATE_270,
    180: Image.Transpose.ROTATE_180,
    270: Image.Transpose.ROTATE_90,
}


@cli.command()
@click.argument("path", type=click.Path(exists=True))
@click.option("--to", "fmt", type=click.Choice(["svg", "png"]), default="svg", show_default=True)
@click.option("--out", "-o", default=None, help="Output directory (default: current dir).")
@click.option("--dpi", default=None, type=float, help="PNG output DPI (default: GT scale ~517).")
@click.option(
    "--rotate",
    type=click.Choice(["0", "90", "180", "270"]),
    default="0",
    show_default=True,
    help="Rotate output clockwise (for notebooks written in landscape).",
)
def convert(path: str, fmt: str, out: str | None, dpi: float | None, rotate: str) -> None:
    """Convert a .nebo file to the specified format."""
    outdir = out or "."
    os.makedirs(outdir, exist_ok=True)
    rot = int(rotate)

    doc = load_document(path)
    stem = os.path.splitext(os.path.basename(path))[0]

    if fmt == "svg":
        if len(doc.pages) == 1:
            svg_text = page_to_svg(doc.pages[0], doc.geometry, rotate=rot)
            outfile = os.path.join(outdir, f"{stem}.svg")
            with open(outfile, "w", encoding="utf-8") as f:
                f.write(svg_text)
            click.echo(outfile)
        else:
            for i, page in enumerate(doc.pages, 1):
                svg_text = page_to_svg(page, doc.geometry, rotate=rot)
                outfile = os.path.join(outdir, f"{stem}-page{i}.svg")
                with open(outfile, "w", encoding="utf-8") as f:
                    f.write(svg_text)
                click.echo(outfile)

    elif fmt == "png":
        px_per_mm = (dpi / 25.4) if dpi else GT_PX_PER_MM
        if len(doc.pages) == 1:
            img = page_to_png(doc.pages[0], doc.geometry, px_per_mm=px_per_mm)
            if rot:
                img = img.transpose(_PNG_ROTATE[rot])
            outfile = os.path.join(outdir, f"{stem}.png")
            img.save(outfile)
            click.echo(outfile)
        else:
            for i, page in enumerate(doc.pages, 1):
                img = page_to_png(page, doc.geometry, px_per_mm=px_per_mm)
                if rot:
                    img = img.transpose(_PNG_ROTATE[rot])
                outfile = os.path.join(outdir, f"{stem}-page{i}.png")
                img.save(outfile)
                click.echo(outfile)

    else:
        click.echo(f"Unsupported format: {fmt}", err=True)
        sys.exit(1)
