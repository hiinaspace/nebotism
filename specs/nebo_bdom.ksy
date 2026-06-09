meta:
  id: nebo_bdom
  title: Kobo/MyScript .nebo BDOM binary DOM
  file-extension: bdom
  endian: le
  encoding: UTF-8
  license: MIT
  ks-version: "0.10"

doc: |
  BDOM is the binary DOM format used in Kobo/MyScript .nebo notebook files.
  Both index.bdom (document-level page order) and pages/<id>/page.bdom (per-page
  structure) use this format.

  The format consists of:
    1. A 4-byte magic "BDOM"
    2. A u16 version number (observed: 2)
    3. Two zero bytes (purpose unknown — possibly padding to 4-byte alignment)
    4. A string table: zero or more length-prefixed UTF-8 strings, terminated by 0xFF
    5. A node tree: a binary structure using string-table indices and raw string
       literals to represent the document/page tree.

  For extracting page IDs in document order, implementations may search the node
  tree for the pattern u32(8) + 8 lowercase-ASCII-letter bytes (page ID slugs).

seq:
  - id: magic
    contents: [0x42, 0x44, 0x4f, 0x4d]  # "BDOM"
    doc: Magic identifier.

  - id: version
    type: u2
    doc: Format version (observed value: 2).

  - id: padding
    size: 2
    doc: Zero padding; purpose unknown.

  - id: string_table
    type: string_table_t
    doc: Indexed string table used by the node tree.

  - id: node_tree
    size-eos: true
    doc: |
      Binary node tree. Page IDs appear as u32(8) immediately followed by exactly
      8 lowercase ASCII bytes [a-z]. To enumerate pages in document order, scan
      for this pattern. The node tree format is complex and partially undocumented;
      see FORMAT.md for what is known.

types:
  string_table_t:
    doc: |
      A sequence of length-prefixed UTF-8 strings terminated by a 0xFF sentinel byte.
      The strings are indexed from 0 and referenced by u32 index in the node tree.
    seq:
      - id: entries
        type: string_entry_t
        repeat: until
        repeat-until: _io.pos >= _root._io.size or _root._io.peek_u1 == 0xff
      - id: terminator
        type: u1
        doc: 0xFF sentinel marking the end of the string table.

  string_entry_t:
    seq:
      - id: length
        type: u4
        doc: Byte length of the following string.
      - id: value
        size: length
        type: str
        doc: UTF-8 string value.
