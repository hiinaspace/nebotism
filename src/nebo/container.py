"""Open .nebo ZIP containers and load pages."""

from __future__ import annotations

import zipfile

from nebo.bdom import parse_page_ids
from nebo.ink import decode_ink
from nebo.metadata import parse_geometry
from nebo.model import Document, Page


def load_document(path: str) -> Document:
    """Load all pages (excluding blank trailing page) from a .nebo file."""
    with zipfile.ZipFile(path) as z:
        geometry = parse_geometry(z)
        page_ids = parse_page_ids(z.read("index.bdom"))
        pages: list[Page] = []
        for page_id in page_ids:
            ink_path = f"pages/{page_id}/ink.bink"
            if ink_path not in z.namelist():
                continue
            raw = z.read(ink_path)
            # Blank trailing pages are exactly the fixed header with no stroke data.
            if len(raw) <= 213:
                continue
            strokes = decode_ink(raw)
            pages.append(Page(page_id=page_id, strokes=strokes))
    return Document(path=path, geometry=geometry, pages=pages)
