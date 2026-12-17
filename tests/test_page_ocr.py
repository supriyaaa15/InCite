"""Synthetic extraction and OCR subprocess contract tests."""

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import fitz

from app.utils import page_ocr
from app.utils.pdf_processing import iter_pages
from app.utils.pdf_validator import validate_pdf_file
from app.utils.upload_errors import UploadErrorCode, UploadValidationError


PHRASE = "The amber telescope tracks lunar frost."


def synthetic_pdf(path, kinds):
    with fitz.open() as document:
        for kind in kinds:
            page = document.new_page(width=420, height=240)
            if kind == "digital":
                page.insert_text((20, 80), "Native research notes.")
            elif kind in ("scan", "white"):
                with fitz.open() as source:
                    original = source.new_page(width=420, height=240)
                    if kind == "scan":
                        original.insert_text((20, 80), PHRASE, fontsize=18)
                    raster = original.get_pixmap(matrix=fitz.Matrix(2, 2))
                    page.insert_image(page.rect, stream=raster.tobytes("png"))
        document.save(path)


class PageOCRTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "synthetic.pdf"

    def test_native_blank_and_white_skip_ocr(self):
        synthetic_pdf(self.path, ["digital", "blank", "white"])
        with patch.object(page_ocr, "_recognize", side_effect=AssertionError):
            self.assertEqual(list(iter_pages(self.path)), [(1, "Native research notes.\n")])

    @unittest.skipUnless(shutil.which("tesseract"), "requires the local Tesseract runtime")
    def test_real_mixed_scan(self):
        synthetic_pdf(self.path, ["digital", "blank", "scan", "white"])
        before = self.path.read_bytes()
        self.assertEqual(list((n, t.strip()) for n, t in iter_pages(self.path)),
                         [(1, "Native research notes."), (3, PHRASE)])
        self.assertEqual(before, self.path.read_bytes())

    def test_blank_and_scan_pass_structural_preflight(self):
        synthetic_pdf(self.path, ["blank", "white"])
        validate_pdf_file(str(self.path))
        self.assertEqual(list(iter_pages(self.path)), [])

    def test_document_budget(self):
        synthetic_pdf(self.path, ["white", "scan"])
        with patch.object(page_ocr.settings, "OCR_MAX_SCAN_PAGES", 1):
            with self.assertRaises(UploadValidationError) as caught:
                list(iter_pages(self.path))
        self.assertEqual(caught.exception.error_code, UploadErrorCode.OCR_LIMIT)

    def test_pixel_limit(self):
        with fitz.open() as pdf:
            page = pdf.new_page(width=1440, height=903)
            pix = page_ocr._render(page)
            self.assertLessEqual(pix.width * pix.height, page_ocr.settings.OCR_MAX_PIXELS)

    def test_ocr_strips_nul_before_indexing(self):
        result = subprocess.CompletedProcess([], 0, b"amber\x00 telescope", b"")
        with patch.object(subprocess, "run", return_value=result):
            self.assertEqual(page_ocr._recognize(b"synthetic"), "amber telescope")

    def test_subprocess_failure_codes(self):
        cases = [
            (FileNotFoundError(), None, UploadErrorCode.OCR_UNAVAILABLE),
            (subprocess.TimeoutExpired("tesseract", 20), None, UploadErrorCode.OCR_TIMEOUT),
            (None, (1, b"", b"eng.traineddata unavailable"), UploadErrorCode.OCR_UNAVAILABLE),
            (None, (1, b"", b"failed"), UploadErrorCode.OCR_FAILED),
            (None, (0, b"  ", b""), UploadErrorCode.OCR_NO_TEXT),
        ]
        for exception, result, expected in cases:
            with self.subTest(expected=expected):
                completed = subprocess.CompletedProcess([], *result) if result else None
                with patch.object(subprocess, "run", side_effect=exception, return_value=completed):
                    with self.assertRaises(UploadValidationError) as caught:
                        page_ocr._recognize(b"synthetic")
                self.assertEqual(caught.exception.error_code, expected)


if __name__ == "__main__":
    unittest.main()
