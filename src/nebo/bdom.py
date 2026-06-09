"""Parse BDOM binary DOM files to extract page order."""

from __future__ import annotations

import re
import struct


def parse_page_ids(data: bytes) -> list[str]:
    """Return page IDs in document order from a BDOM file."""
    assert data[:4] == b"BDOM", f"bad magic: {data[:4]!r}"

    # String table: sequence of (u32-LE length, utf-8 bytes) starting at byte 10,
    # terminated by 0xFF.
    strtab_end = data.index(b"\xff", 10)

    # Node tree follows. Page IDs are 8-char lowercase slugs stored as
    # length-prefixed strings: u32-LE(8) immediately followed by 8 [a-z] bytes.
    node_tree = data[strtab_end + 1 :]
    ids = [m.group(1).decode() for m in re.finditer(rb"\x08\x00\x00\x00([a-z]{8})", node_tree)]
    return ids


def parse_string_table(data: bytes) -> list[str]:
    """Return the string table entries (for debugging/FORMAT.md)."""
    assert data[:4] == b"BDOM"
    pos = 10
    strings = []
    while pos < len(data) and data[pos] != 0xFF:
        length = struct.unpack_from("<I", data, pos)[0]
        pos += 4
        strings.append(data[pos : pos + length].decode("utf-8", errors="replace"))
        pos += length
    return strings
