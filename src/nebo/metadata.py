"""Parse .nebo ZIP metadata: meta.json and rel.json."""

from __future__ import annotations

import json
import zipfile

from nebo.model import DeviceGeometry


def parse_geometry(z: zipfile.ZipFile) -> DeviceGeometry:
    meta = json.loads(z.read("meta.json"))
    kobo = meta["iink-user-metadata"]["kobo"]
    return DeviceGeometry(
        width_px=kobo["geometry"]["width"],
        height_px=kobo["geometry"]["height"],
        dpi_x=kobo["dpi"]["x"],
        dpi_y=kobo["dpi"]["y"],
    )


def parse_meta_json(z: zipfile.ZipFile) -> dict:
    return json.loads(z.read("meta.json"))


def parse_rel_json(z: zipfile.ZipFile) -> dict:
    return json.loads(z.read("rel.json"))
