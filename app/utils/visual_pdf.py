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
_TICK = re.compile(r"^[+\-−]?(?:\d[\d,.]*|\.\d+)(?:[eE][+\-]?\d+)?%?$")
_UNIT = re.compile(r"(?:%|°|\b(?:mg|µg|g|kg|mL|km|m|s|ms|Hz|NTU|ppm|ppb)\b|\b\w+/\w+\b)")
_CHART_MARGIN = 80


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


def _grid(page_drawings, crop):
    """Find regularly spaced horizontal grid lines anchored inside this crop."""
    groups = {}
    for path in page_drawings:
        for item in path["items"]:
            if item[0] != "l":
                continue
            a, b = item[1:]
            left, right = sorted((a.x, b.x))
            if abs(a.y - b.y) <= 0.5 and min(right, crop.x1) - max(left, crop.x0) >= 0.65 * crop.width:
                groups.setdefault((round(left), round(right)), set()).add(round((a.y + b.y) / 2, 1))
    matches = []
    for (left, right), values in groups.items():
        lines = sorted(y for y in values if crop.y0 - _CHART_MARGIN <= y <= crop.y1 + _CHART_MARGIN)
        for index in range(len(lines) - 2):
            step = lines[index + 1] - lines[index]
            if step < 5:
                continue
            stop = index + 2
            while stop < len(lines) and abs(lines[stop] - lines[stop - 1] - step) <= max(1.5, 0.1 * step):
                stop += 1
            grid = lines[index:stop]
            anchors = sum(crop.y0 <= y <= crop.y1 for y in grid)
            if len(grid) >= 3 and anchors >= 2:
                matches.append((anchors, len(grid), left, right, grid))
    if not matches:
        return None
    matches.sort(key=lambda match: match[:2], reverse=True)
    if len(matches) > 1 and matches[0][:2] == matches[1][:2] and matches[0][2:] != matches[1][2:]:
        return None
    return matches[0][2:]


def _chart_region(page, region):
    original = fitz.Rect([value / 1000 for value in region.box])
    images = [fitz.Rect(image["bbox"]) for image in page.get_image_info()]
    if any((box & original).get_area() > 0.60 * original.get_area() for box in images):
        return region
    paths = page.get_drawings()
    if sum(len(path["items"]) for path in paths) > 240:
        return region
    grid = _grid(paths, original)
    if grid is None:
        return region
    left, right, lines = grid
    top, bottom = lines[0], lines[-1]
    words = page.get_text("words", flags=fitz.TEXTFLAGS_TEXT)
    ticks = [(box, level) for x0, y0, x1, y1, value, *_ in words if _TICK.fullmatch(value)
             for box in [fitz.Rect(x0, y0, x1, y1)]
             for level in lines
             if (left - 52 <= x0 < x1 <= left + 2 or right - 2 <= x0 < x1 <= right + 52)
             and abs((y0 + y1) / 2 - level) <= max(5, box.height * 0.6)]
    if len({level for _, level in ticks}) < 2:
        return region

    expanded = original | fitz.Rect(left, top, right, bottom)
    for box, _ in ticks:
        expanded |= box
    # Capture the unit near an axis. Keep the crop local rather than pulling in
    # text from the surrounding page or the title of the next plot.
    for x0, y0, x1, y1, value, *_ in words:
        by_axis = left - 52 <= x0 <= left + 36 or right - 36 <= x0 <= right + 52
        above_grid = top - 44 <= y0 and y1 <= top + 4
        beside_grid = top <= y0 <= bottom and (x1 <= left + 2 or x0 >= right - 2)
        if by_axis and (above_grid or beside_grid) and _UNIT.search(value):
            expanded |= fitz.Rect(x0, y0, x1, y1)

    # A small colored swatch and a short, aligned text line identify an external
    # legend entry. A vertical corridor limits association to this chart.
    text_lines = [fitz.Rect(line["bbox"]) for block in page.get_text("dict", flags=fitz.TEXTFLAGS_TEXT)["blocks"]
                  for line in block.get("lines", ()) if line.get("spans")]
    for path in paths:
        swatch = fitz.Rect(path["rect"])
        if not path.get("fill") or not (3 <= swatch.width <= 24 and 3 <= swatch.height <= 18):
            continue
        if not (top - 32 <= swatch.y0 <= swatch.y1 <= bottom + 28
                and left - 40 <= swatch.x0 <= right + 50):
            continue
        text_box = fitz.Rect(swatch.x1, swatch.y0 - 9, swatch.x1 + 115, swatch.y1 + 9)
        candidates = [line for line in text_lines if text_box.contains(line)]
        if len(candidates) == 1:
            label = candidates[0]
            if 0 <= label.x0 - swatch.x1 <= 12 and abs((label.y0 + label.y1 - swatch.y0 - swatch.y1) / 2) <= 7:
                expanded |= swatch | label

    bounds = page.rect * page.derotation_matrix
    expanded = (expanded + (-2, -2, 2, 2)) & bounds
    limit = original + (-_CHART_MARGIN, -_CHART_MARGIN, _CHART_MARGIN, _CHART_MARGIN)
    if not limit.contains(expanded) or expanded.get_area() > 0.76 * bounds.get_area():
        return region
    neighbors = [fitz.Rect(box) for box in page.cluster_drawings(drawings=paths, x_tolerance=18, y_tolerance=18)]
    neighbors.extend(images)
    for box in neighbors:
        if (not box.is_empty and not box.intersects(original) and box.intersects(expanded)
                and min(box.width, box.height) >= 30):
            return region
    return FigureRegion(tuple(round(value * 1000) for value in expanded), region.caption, region.score)


def prepare_figure(page, region):
    """Use one final box for the crop, its citation, and its evidence identity."""
    with _pdf_text_lock:
        region = _chart_region(page, region)
    return region, render_figure(page, region)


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
    with fitz.open(stream=pdf_bytes, filetype="pdf") as pdf:
        if not 1 <= page_number <= pdf.page_count:
            return None
        page = pdf[page_number - 1]
        with _pdf_text_lock:
            regions = sorted(figure_regions(page, question), key=lambda region: -region.score)
        if not regions or (not explicit and not regions[0].score):
            return None
        if len(regions) > 1 and regions[0].score == regions[1].score:
            return (regions[0], None) if not explicit else None
        region = regions[0]
        return prepare_figure(page, region)
