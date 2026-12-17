"""
PDF loading + chunking. Originally prototyped in scripts/test_ingestion.py
(Day 3-4) as a standalone script; promoted here once proven correct, so
both the real app (ingestion_service.py) and the test scripts share one
implementation instead of two copies drifting apart.
"""

import re

import fitz  # PyMuPDF

from app.utils.page_ocr import ScanReader


class _LayoutText(str):
    """Text from an accepted layout, with block boundaries to retain in chunks."""


def _two_column_text(page, textpage, native: str) -> str:
    if page.rotation:
        return native

    blocks = [
        (*block[:4], block[4].replace("\x00", ""))
        for block in textpage.extractBLOCKS()
        if block[6] == 0 and block[4].replace("\x00", "").strip()
    ]
    if " ".join(block[4] for block in blocks).split() != native.split():
        return native

    # Only consider a two-column body around the page midpoint.
    middle = page.rect.width / 2
    left, right, spanning = [], [], []
    for block in blocks:
        x0, _, x1, _, _ = block
        if x1 <= middle:
            left.append(block)
        elif x0 >= middle:
            right.append(block)
        else:
            spanning.append(block)
    if min(len(left), len(right)) < 2 or len(spanning) > 1:
        return native

    left.sort(key=lambda block: block[1])
    right.sort(key=lambda block: block[1])
    left_edge = min(block[0] for block in left)
    left_end = max(block[2] for block in left)
    right_edge = min(block[0] for block in right)
    right_end = max(block[2] for block in right)
    left_width, right_width = left_end - left_edge, right_end - right_edge
    # A distinct gutter and comparably wide columns help rule out sidebars.
    if right_edge - left_end < 0.04 * page.rect.width:
        return native
    if min(left_width, right_width) < max(0.18 * page.rect.width, 0.65 * max(left_width, right_width)):
        return native

    for column in (left, right):
        if any(a[3] > b[1] for a, b in zip(column, column[1:])):
            return native
    shared_height = min(left[-1][3], right[-1][3]) - max(left[0][1], right[0][1])
    taller_column = max(left[-1][3] - left[0][1], right[-1][3] - right[0][1])
    if shared_height < 0.6 * taller_column:
        return native

    if spanning:
        x0, _, x1, bottom, _ = spanning[0]
        if bottom > min(left[0][1], right[0][1]):
            return native
        if x0 > left_edge + left_width / 2 or x1 < right_edge + right_width / 2:
            return native

    # Every source block belongs to exactly one group. Repeated text stays repeated.
    return _LayoutText("\n\n".join(" ".join(block[4].split()) for block in spanning + left + right))


def iter_pages(pdf_path: str, *, check_active=None):
    """
    Yields non-empty pages one at a time as (page_number, page_text).

    This is the streaming form used by ingestion so it can process a PDF
    incrementally instead of materializing the entire page list first.
    """
    scans = ScanReader(check_active)
    with fitz.open(pdf_path) as pdf:
        for i, page in enumerate(pdf, start=1):
            textpage = page.get_textpage(flags=fitz.TEXTFLAGS_TEXT)
            text = textpage.extractText().replace("\x00", "")
            if text.strip():
                try:
                    text = _two_column_text(page, textpage, text)
                except Exception:
                    # Layout is optional when native extraction has already succeeded.
                    pass
            if not text.strip():
                text = scans.extract(page)
            if text.strip():
                yield i, text


def load_pages(pdf_path: str) -> list[tuple[int, str]]:
    """
    Returns [(page_number, page_text), ...]. Page numbers start at 1.

    Uses PyMuPDF (fitz) instead of pdfplumber — measured via the
    ingestion timing instrumentation (see ingestion_service.py) as the
    dominant bottleneck on larger PDFs: pdfplumber's PDF Loading stage
    alone was 44.48s of a 47.11s total on a 30-page document. PyMuPDF's
    C-based rendering engine is dramatically faster for plain text
    extraction, at the cost of less sophisticated layout/table detection
    than pdfplumber — an acceptable trade-off here since this pipeline
    only needs raw extractable text, not structured layout data.
    """
    return list(iter_pages(pdf_path))


def chunk_text(text: str, chunk_size: int, overlap: int) -> list[str]:
    """Word-based overlapping chunks. See docs/design-decisions.md for the
    known limitation around small trailing chunks."""
    words = text.split()
    if not words:
        return []

    spans = list(re.finditer(r"\S+", text)) if isinstance(text, _LayoutText) else None
    chunks = []
    start = 0
    while start < len(words):
        end = start + chunk_size
        if spans is None:
            chunks.append(" ".join(words[start:end]))
        else:
            chunks.append(text[spans[start].start():spans[min(end, len(words)) - 1].end()])
        if end >= len(words):
            break
        start = end - overlap

    return chunks