"""Synthetic fixtures for the bordered table extraction contract."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import fitz

from app.utils.pdf_processing import chunk_text, iter_pages
from app.utils.pdf_tables import TablePage


READINGS = [
    ("Station", "Temp (C)", "Delta (mm)"),
    ("North", "-2.50", "0.00"),
    ("East", "3.125", ""),
    ("West", "-2.50", "0.00"),
]
EAST = 'Station: East | Temp (C): 3.125 | Delta (mm): ""'
CAPTION = "Table 1. Station readings."


def write_readings_pdf(path, *, mode="bordered", prose=False, blank_first=False, rows=READINGS):
    with fitz.open() as pdf:
        if blank_first:
            pdf.new_page(width=550, height=430)
        page = pdf.new_page(width=550, height=max(430, 150 + 28 * len(rows)))
        xs, top, height = (50, 190, 320, 450), 115, 28
        merged = mode == "merged"
        if merged:
            rows = [("Station", "Measurements", ""), ("", "Temp (C)", "Delta (mm)"), *rows[1:]]
        if prose:
            page.insert_text((50, 65), "Ordinary paragraph before the table.")
            page.insert_text((50, 90), CAPTION)
        for i, row in enumerate(rows):
            for x, value in zip(xs, row):
                if value:
                    page.insert_text((x + 7, top + i * height + 18), value)
        bottom = top + height * len(rows)
        if mode != "borderless":
            for i in range(len(rows) + 1):
                y = top + i * height
                page.draw_line((xs[1] if merged and i == 1 else xs[0], y), (xs[-1], y))
            for i, x in enumerate(xs):
                page.draw_line((x, top + height if merged and i == 2 else top), (x, bottom))
        if prose:
            page.insert_text((50, bottom + 40), "Ordinary paragraph after the table.")
        if mode == "alongside":
            page.insert_text((465, top + 15), "Margin note", fontsize=9)
        native = page.get_text()
        pdf.save(path)
        return native


class TableExtractionTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.path = Path(scratch.name) / "synthetic.pdf"

    def test_readings_keep_associations_precision_empty_cells_and_repeated_values(self):
        write_readings_pdf(self.path)
        [(page, content)] = list(iter_pages(self.path))
        self.assertEqual(page, 1)
        self.assertIsInstance(content, TablePage)
        [chunk] = chunk_text(content, 100, 10)
        self.assertEqual(chunk.splitlines(), [
            "Station: North | Temp (C): -2.50 | Delta (mm): 0.00",
            EAST,
            "Station: West | Temp (C): -2.50 | Delta (mm): 0.00",
        ])

    def test_repeated_rows_are_not_deduplicated(self):
        write_readings_pdf(self.path, rows=[*READINGS, READINGS[2]])
        [(_, content)] = list(iter_pages(self.path))
        [chunk] = chunk_text(content, 100, 0)
        self.assertEqual(chunk.splitlines().count(EAST), 2)

    def test_prose_title_and_physical_page_preserved(self):
        write_readings_pdf(self.path, prose=True, blank_first=True)
        [(page, content)] = list(iter_pages(self.path))
        self.assertEqual(page, 2)
        before, table, after = chunk_text(content, 100, 10)
        self.assertEqual(before, f"Ordinary paragraph before the table. {CAPTION}")
        self.assertEqual(after, "Ordinary paragraph after the table.")
        self.assertIn(EAST, table)
        self.assertNotIn(CAPTION, table)

    def test_row_groups_repeat_headers_and_oversized_row_uses_fallback(self):
        native = write_readings_pdf(self.path)
        [(_, content)] = list(iter_pages(self.path))
        chunks = chunk_text(content, 12, 2)
        self.assertEqual(chunks, list(content.rows))
        self.assertTrue(all(len(chunk.split()) <= 12 for chunk in chunks))
        self.assertEqual(chunk_text(content, 5, 2), chunk_text(native, 5, 2))

    def test_oversized_grid_keeps_native_text(self):
        native = write_readings_pdf(self.path, rows=[READINGS[0], *([READINGS[1]] * 100)])
        self.assertEqual(list(iter_pages(self.path)), [(1, native)])

    def test_unsupported_layouts_keep_existing_extraction(self):
        for mode in ("borderless", "merged", "alongside"):
            with self.subTest(mode=mode):
                native = write_readings_pdf(self.path, mode=mode)
                self.assertEqual(list(iter_pages(self.path)), [(1, native)])

    def test_unclear_headers_keep_existing_extraction(self):
        for header in (("Station", "", "Delta (mm)"), ("Station", "Reading", "Reading"), READINGS[1]):
            with self.subTest(header=header):
                native = write_readings_pdf(self.path, rows=[header, *READINGS[1:]])
                self.assertEqual(list(iter_pages(self.path)), [(1, native)])

    def test_row_syntax_in_native_cell_text_keeps_existing_extraction(self):
        for value in ('""', "East | West"):
            with self.subTest(value=value):
                native = write_readings_pdf(self.path, rows=[*READINGS[:2], (value, "3.125", ""), READINGS[3]])
                self.assertEqual(list(iter_pages(self.path)), [(1, native)])

    def test_cropped_or_missing_word_does_not_publish_table(self):
        native = write_readings_pdf(self.path)
        read_words = fitz.TextPage.extractWORDS

        def drop_number(textpage):
            return [word for word in read_words(textpage) if word[4] != "3.125"]

        with patch.object(fitz.TextPage, "extractWORDS", drop_number):
            self.assertEqual(list(iter_pages(self.path)), [(1, native)])

    def test_detector_exception_restores_global_glyph_setting(self):
        native = write_readings_pdf(self.path)
        setting = fitz.TOOLS.set_small_glyph_heights()

        def fail(*args, **kwargs):
            fitz.TOOLS.set_small_glyph_heights(not setting)
            raise RuntimeError("synthetic detector failure")

        with patch.object(fitz.Page, "find_tables", fail):
            self.assertEqual(list(iter_pages(self.path)), [(1, native)])
        self.assertEqual(fitz.TOOLS.set_small_glyph_heights(), setting)
