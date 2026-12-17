"""Validate one ruled digital table against the native page before replacing text."""

from collections import Counter
from dataclasses import dataclass
import re

import fitz


@dataclass(frozen=True)
class TablePage:
    before: str
    rows: tuple[str, ...]
    after: str
    fallback: str


def _validated_rows(table, textpage, region, removed):
    if not (3 <= table.row_count and 2 <= table.col_count
            and table.row_count * table.col_count <= 300):
        return None
    geometry = [row.cells for row in table.rows]
    if any(len(row) != table.col_count or None in row for row in geometry):
        return None

    # A rectangular grid has the same column edges in every row, and no spans.
    x_edges = [geometry[0][0][0]] + [cell[2] for cell in geometry[0]]
    y_edges = [geometry[0][0][1]] + [row[0][3] for row in geometry]
    for edges in (x_edges, y_edges):
        if any(a >= b for a, b in zip(edges, edges[1:])):
            return None
    rectangles = []
    for y, row in enumerate(geometry):
        for x, cell in enumerate(row):
            if tuple(cell) != (x_edges[x], y_edges[y], x_edges[x + 1], y_edges[y + 1]):
                return None
            rectangles.append(fitz.Rect(cell))

    raw = table.extract()
    if len(raw) != table.row_count or any(len(row) != table.col_count or None in row for row in raw):
        return None
    rows = [[" ".join(value.replace("\x00", "").split()) for value in row] for row in raw]
    headers = rows[0]
    empty_cell = '""'
    # Keep literal cell text distinguishable from the row syntax and blank marker.
    if any("|" in value or value == empty_cell for row in rows for value in row):
        return None
    if any(": " in header for header in headers):
        return None
    if (table.header.external or len({name.casefold() for name in headers}) != len(headers)
            or any(not name or not name[0].isalpha() for name in headers)):
        return None
    # The first row alone is weak evidence of a header. Require a numeric data column.
    if not any(all(re.match(r"^[+\-−]?\d", row[x]) for row in rows[1:])
               for x in range(table.col_count)):
        return None

    assigned = [[] for _ in rectangles]
    for word in textpage.extractWORDS():
        box = fitz.Rect(word[:4])
        if not box.intersects(region):
            continue
        matches = [i for i, cell in enumerate(rectangles) if cell.contains(box)]
        if len(matches) != 1:
            return None
        assigned[matches[0]].append(word[4].replace("\x00", ""))
    values = [value for row in rows for value in row]
    if any(tokens != value.split() for tokens, value in zip(assigned, values)):
        return None
    if Counter(removed.split()) != Counter(token for value in values for token in value.split()):
        return None

    return tuple(
        " | ".join(f"{header}: {value or empty_cell}" for header, value in zip(headers, row))
        for row in rows[1:]
    )


def extract_table_page(page, textpage, blocks, native, fallback, order_prose):
    """Return a replacement only if the entire page can be reconciled."""
    if page.rotation or " ".join(block[4] for block in blocks).split() != native.split():
        return None
    if len(native.split()) > 3000:
        return None
    drawing_items = sum(len(path["items"]) for path in page.get_drawings())
    if not 3 <= drawing_items <= 400:
        return None

    # PyMuPDF 1.24.10 changes global glyph-height mode and uses shared table
    # buffers. The caller holds the text lock through both detection and extraction.
    previous = fitz.TOOLS.set_small_glyph_heights()
    try:
        tables = page.find_tables(strategy="lines").tables
        if len(tables) != 1:
            return None
        table = tables[0]
        region = fitz.Rect(table.bbox)
        before, removed, after = [], [], []
        for block in blocks:
            box = fitz.Rect(block[:4])
            if region.contains(box):
                removed.append(block[4])
            elif box.y1 <= region.y0:
                before.append(block)
            elif box.y0 >= region.y1:
                after.append(block)
            else:
                # A shared or side-by-side block has unclear reading order.
                return None
        if not removed:
            return None
        rows = _validated_rows(table, textpage, region, " ".join(removed))
        if rows is None:
            return None
    finally:
        fitz.TOOLS.set_small_glyph_heights(previous)

    def prose(band):
        text = "".join(block[4] for block in band)
        return order_prose(page, band, text)

    return TablePage(prose(before), rows, prose(after), fallback)
