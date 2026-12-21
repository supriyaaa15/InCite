"""Find and render bounded figure regions in the original PDF."""

from dataclasses import dataclass
import json
import math
import re

import fitz

from app.utils.pdf_processing import _pdf_text_lock


MAX_IMAGE_BYTES = 1_000_000
_MAX_PIXELS = 1_200_000
_MAX_EDGE = 1600
_FIGURE_LABEL = re.compile(r"\b(?:fig(?:ure)?\.?|chart|diagram)\s+([0-9]+(?:\.[0-9]+)*[a-z]?)\b", re.IGNORECASE)
_CAPTION_SEPARATOR = re.compile(r"[.:]\s")
_COMPACT_RASTER_MIN_AREA = 0.025
_STOP = set("a an and are about at by can chart diagram do does figure fig graph how in is it of on or show tell the this to was what when where which who with you".split())


@dataclass(frozen=True)
class FigureRegion:
    box: tuple[int, int, int, int]
    caption: str
    score: int


def _terms(text):
    return set(re.findall(r"[^\W_]+", text.casefold())) - _STOP


def figure_labels(text):
    return {label.casefold() for label in _FIGURE_LABEL.findall(text)}


def mentions_figure_caption(text, label):
    return any(match[1].casefold() == label and _CAPTION_SEPARATOR.match(text, match.end())
               for match in _FIGURE_LABEL.finditer(text))


def figure_regions(page, question, *, catalog=False):
    """Return placements in unrotated CropBox space, in thousandths of a point."""
    bounds = page.rect * page.derotation_matrix
    area = bounds.get_area()
    if area <= 0:
        return []
    textpage = page.get_textpage(flags=fitz.TEXTFLAGS_TEXT)
    blocks = textpage.extractBLOCKS()
    images = page.get_image_info()
    if len(blocks) > 250 or len(images) > 48:
        return []
    # A scan background can masquerade as a figure; leave it to ordinary OCR.
    if any((fitz.Rect(image["bbox"]) & bounds).get_area() > 0.72 * area for image in images):
        return []
    drawings = page.get_drawings()
    if sum(len(path["items"]) for path in drawings) > 240:
        return []
    tables = []
    if not page.rotation and len(drawings) >= 3:
        # 1.24.10 changes shared glyph settings and table buffers.
        previous = fitz.TOOLS.set_small_glyph_heights()
        try:
            tables = [fitz.Rect(table.bbox) for table in page.find_tables(strategy="lines_strict").tables
                      if table.row_count >= 3 and table.col_count >= 2]
        finally:
            fitz.TOOLS.set_small_glyph_heights(previous)
    captions = []
    for block in textpage.extractDICT()["blocks"]:
        for line in block.get("lines", ()):
            text = "".join(span["text"] for span in line["spans"]).strip()
            if (_FIGURE_LABEL.match(text) and "\x00" not in text
                    and len(json.dumps(text, ensure_ascii=False).encode("utf-8")) <= 600):
                captions.append((fitz.Rect(line["bbox"]), text))
    paths = [fitz.Rect(path["rect"]) for path in drawings]
    vectors = [box for box in page.cluster_drawings(drawings=drawings, x_tolerance=18, y_tolerance=18)
               if sum(box.contains(path) for path in paths) >= 2]
    requested = figure_labels(question)
    if len(requested) > 1:
        return []
    matches = []
    rasters = [(fitz.Rect(image["bbox"]), True) for image in images]
    for box, is_raster in [*rasters, *((vector, False) for vector in vectors)]:
        box &= bounds
        fraction = box.get_area() / area
        if not _COMPACT_RASTER_MIN_AREA <= fraction <= 0.65 or min(box.width, box.height) < 48:
            continue
        if box.y1 < bounds.y0 + 0.16 * bounds.height or box.y0 > bounds.y1 - 0.16 * bounds.height:
            continue
        if any((box & table).get_area() > 0.45 * box.get_area() for table in tables):
            continue
        nearby = [(rect, caption) for rect, caption in captions
                  if 0 <= rect.y0 - box.y1 <= 42
                  and min(box.x1, rect.x1) > max(box.x0, rect.x0)]
        caption = ""
        label = None
        if len(nearby) == 1:
            caption_box, caption = nearby[0]
            label = _FIGURE_LABEL.match(caption)
        if requested and (label is None or label[1].casefold() not in requested):
            continue
        compact = fraction < 0.045
        if compact:
            # Catalog discovery still requires a uniquely aligned numbered
            # caption. The direct path additionally matches the user's number.
            if not (is_raster and label is not None and (requested or catalog)
                    and _CAPTION_SEPARATOR.match(caption, label.end())
                    and min(box.x1, caption_box.x1) - max(box.x0, caption_box.x0) >= 0.7 * box.width):
                continue
        pad = min(24, 0.20 * min(box.width, box.height))
        crop = fitz.Rect(box.x0 - pad, box.y0 - pad, box.x1 + pad, box.y1 + pad) & bounds
        if compact:
            crop.y1 = min(crop.y1, caption_box.y0)
        if crop.get_area() > 0.76 * area:
            continue
        key = tuple(round(value * 1000) for value in crop)
        if any(key == match.box for match in matches):
            continue
        score = 1 if requested else len(_terms(question) & _terms(caption))
        matches.append(FigureRegion(key, caption, score))
    return matches


def render_figure(page, region):
    clip = fitz.Rect([value / 1000 for value in region.box]) * page.rotation_matrix
    clip &= page.rect
    if clip.is_empty or clip.get_area() >= page.rect.get_area():
        return None
    scale = min(2.5, (_MAX_EDGE - 2) / max(clip.width, clip.height),
                math.sqrt((_MAX_PIXELS - 4 * _MAX_EDGE) / clip.get_area()))
    if scale < 1.0 or min(clip.width, clip.height) * scale < 160:
        return None
    pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), clip=clip, colorspace=fitz.csRGB,
                          alpha=False, annots=False)
    if pix.width * pix.height > _MAX_PIXELS or max(pix.width, pix.height) > _MAX_EDGE:
        return None
    image = pix.tobytes("png")
    return image if 0 < len(image) <= MAX_IMAGE_BYTES else None


def inspect_figures(pdf_bytes, page_number, question, *, explicit):
    """Return a unique best local match and its image, or no candidate."""
    with _pdf_text_lock, fitz.open(stream=pdf_bytes, filetype="pdf") as pdf:
        if not 1 <= page_number <= pdf.page_count:
            return None
        page = pdf[page_number - 1]
        regions = sorted(figure_regions(page, question), key=lambda region: -region.score)
        if not regions or (not explicit and not regions[0].score):
            return None
        if len(regions) > 1 and regions[0].score == regions[1].score:
            return (regions[0], None) if not explicit else None
        region = regions[0]
        return region, render_figure(page, region)
