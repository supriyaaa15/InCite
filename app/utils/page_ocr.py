"""Selective English OCR. Input image and recognized text travel through pipes only."""

import math
import os
import subprocess
from threading import BoundedSemaphore

import fitz

from app.core.config import settings
from app.utils.upload_errors import UploadErrorCode, UploadValidationError


_slots = BoundedSemaphore(settings.OCR_CONCURRENCY)


def _is_scan(page):
    # Image placements include inline images. Ignore small logos on otherwise empty pages.
    for image in page.get_image_info():
        visible = (fitz.Rect(image["bbox"]) * page.rotation_matrix) & page.rect
        if visible.get_area() >= 0.10 * page.rect.get_area():
            return True
    return False


def _render(page):
    width, height = page.rect.width, page.rect.height
    scale = min(settings.OCR_DPI / 72, math.sqrt(settings.OCR_MAX_PIXELS / (width * height)))
    # MuPDF rounds dimensions outwards. Check the actual integer bounds before allocating.
    while True:
        matrix = fitz.Matrix(scale, scale)
        bounds = (page.rect * matrix).irect
        if bounds.width * bounds.height <= settings.OCR_MAX_PIXELS:
            break
        scale *= 0.95
    return page.get_pixmap(matrix=matrix, colorspace=fitz.csGRAY, alpha=False, annots=False)


def _recognize(image):
    try:
        result = subprocess.run(
            ["tesseract", "stdin", "stdout", "-l", "eng"],
            input=image, capture_output=True, timeout=settings.OCR_PAGE_TIMEOUT_SECONDS,
            env={key: os.environ[key] for key in ("PATH", "SystemRoot", "TESSDATA_PREFIX")
                 if key in os.environ} | {"OMP_THREAD_LIMIT": "1"}, check=False,
        )
    except OSError:
        raise UploadValidationError(UploadErrorCode.OCR_UNAVAILABLE) from None
    except subprocess.TimeoutExpired:
        raise UploadValidationError(UploadErrorCode.OCR_TIMEOUT) from None
    if result.returncode:
        unavailable = b"traineddata" in result.stderr or b"load any languages" in result.stderr
        code = UploadErrorCode.OCR_UNAVAILABLE if unavailable else UploadErrorCode.OCR_FAILED
        raise UploadValidationError(code)
    text = result.stdout.decode("utf-8").replace("\x00", "")
    if not any(char.isalnum() for char in text):
        raise UploadValidationError(UploadErrorCode.OCR_NO_TEXT)
    return text


class ScanReader:
    """One budget per document and one process-wide gate for raster and OCR memory."""

    def __init__(self, check_active=None):
        self.check_active = check_active or (lambda: None)
        self.scan_pages = 0

    def extract(self, page):
        if not _is_scan(page):
            return ""
        self.scan_pages += 1
        if self.scan_pages > settings.OCR_MAX_SCAN_PAGES:
            raise UploadValidationError(UploadErrorCode.OCR_LIMIT)
        self.check_active()
        while not _slots.acquire(timeout=1):
            self.check_active()
        try:
            self.check_active()
            pix = _render(page)
            # White (including near-white) paper can be a full-page raster.
            if min(pix.samples_mv) >= 250:
                return ""
            self.check_active()
            text = _recognize(pix.tobytes("png"))
            self.check_active()
            return text
        finally:
            _slots.release()
