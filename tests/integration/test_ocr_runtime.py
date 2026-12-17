"""Run in the OCR candidate against an empty disposable PostgreSQL and temporary Chroma."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch
from uuid import uuid4


@unittest.skipUnless(os.environ.get("INCITE_OCR_DISPOSABLE") == "1", "requires disposable OCR runtime")
class OCRRuntimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from app.core.config import settings
        from app.core.database import engine
        from sqlalchemy import inspect
        from alembic import command
        from alembic.config import Config

        if (str(engine.url) != "postgresql://postgres@127.0.0.1/ocr_check"
                or settings.CHROMA_PERSIST_PATH != "/tmp/ocr-check-chroma"
                or Path(settings.CHROMA_PERSIST_PATH).exists() or inspect(engine).get_table_names()):
            raise RuntimeError("Expected empty isolated OCR test stores")
        command.upgrade(Config("alembic.ini"), "head")

    def setUp(self):
        from app.core.database import SessionLocal
        from app.models import User, Collection
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "synthetic.pdf"
        self.owner, self.collection, self.doc = [uuid4() for _ in range(3)]
        with SessionLocal.begin() as db:
            db.add(User(id=self.owner, email=f"{self.owner}@example.test", hashed_password="synthetic"))
            db.flush()
            db.add(Collection(id=self.collection, user_id=self.owner, name="Synthetic study"))

    def register(self, pages):
        from test_page_ocr import synthetic_pdf
        from app.core.database import SessionLocal
        from app.models import Document
        from app.utils.pdf_validator import validate_pdf_file
        synthetic_pdf(self.path, pages)
        validate_pdf_file(str(self.path))
        with SessionLocal.begin() as db:
            db.add(Document(id=self.doc, collection_id=self.collection, filename="synthetic.pdf",
                            file_path=str(self.path)))

    def check_success(self, pages, physical_page):
        from test_page_ocr import PHRASE
        from app.core.database import SessionLocal
        from app.models import Chunk, Document
        from app.services import ingestion_service, retrieval_service
        from app.utils import page_ocr
        from sqlalchemy import select

        self.register(pages)
        recognize = page_ocr._recognize

        def timed(image):
            start = time.perf_counter()
            result = recognize(image)
            print(f"Synthetic OCR: {result.strip()} ({time.perf_counter() - start:.3f}s)")
            return result

        with patch.object(page_ocr, "_recognize", side_effect=timed) as called:
            ingestion_service.ingest_document(str(self.doc))
        self.assertEqual(called.call_count, 1)
        with SessionLocal() as db:
            doc = db.get(Document, self.doc)
            self.assertEqual(doc.status.value, "ready", doc.error_code)
            chunks = db.scalars(select(Chunk).where(Chunk.document_id == self.doc)
                                .order_by(Chunk.page_number)).all()
            expected = [(physical_page, PHRASE)]
            if "digital" in pages:
                expected.insert(0, (1, "Native research notes."))
            self.assertEqual(doc.page_count, len(expected))
            self.assertEqual([(c.page_number, c.content) for c in chunks], expected)
            self.assertEqual([c.chroma_id for c in chunks],
                             [f"{self.doc}_p{n}_c0" for n, _ in expected])
            query = "Which instrument tracks lunar frost?"
            results = retrieval_service.retrieve(self.collection, query, db)
            cards = retrieval_service.to_public(retrieval_service.build_citations(results), query)
            self.assertEqual(cards[0]["document_id"], str(self.doc))
            self.assertEqual(cards[0]["page_number"], physical_page)
            self.assertEqual(cards[0]["excerpt"], PHRASE)

    def test_scan(self):
        self.check_success(["scan"], 1)

    def test_mixed(self):
        self.check_success(["digital", "blank", "scan", "white"], 3)

    def test_blank(self):
        from app.services import ingestion_service
        from app.core.database import SessionLocal
        from app.models import Document
        self.register(["blank", "white"])
        ingestion_service.ingest_document(str(self.doc))
        with SessionLocal() as db:
            doc = db.get(Document, self.doc)
            self.assertEqual((doc.status.value, doc.error_code), ("failed", "NO_EXTRACTABLE_TEXT"))

    def test_failure_after_flushing(self):
        from app.core.database import SessionLocal
        from app.core.chroma_client import get_collection_store
        from app.models import Document, Chunk
        from app.services import ingestion_service, retrieval_service
        from app.utils import page_ocr
        from app.utils.upload_errors import UploadErrorCode, UploadValidationError
        from sqlalchemy import select
        self.register(["digital", "scan"])
        with patch.object(ingestion_service, "BATCH_SIZE", 1), patch.object(
            page_ocr, "_recognize", side_effect=UploadValidationError(UploadErrorCode.OCR_TIMEOUT)
        ):
            ingestion_service.ingest_document(str(self.doc))
        with SessionLocal() as db:
            doc = db.get(Document, self.doc)
            self.assertEqual((doc.status.value, doc.error_code), ("failed", "OCR_TIMEOUT"))
            self.assertIsNone(db.scalar(select(Chunk.id).where(Chunk.document_id == self.doc)))
            self.assertEqual(get_collection_store(str(self.collection)).count(), 0)
            self.assertEqual(retrieval_service.retrieve(self.collection, "research notes", db), [])

    def test_table_retrieval_preserves_row_and_physical_page(self):
        from app.core.database import SessionLocal
        from app.models import Chunk, Document
        from app.services import ingestion_service, retrieval_service
        from sqlalchemy import select
        from test_pdf_tables import EAST, write_readings_pdf

        write_readings_pdf(self.path, prose=True, blank_first=True)
        with SessionLocal.begin() as db:
            db.add(Document(id=self.doc, collection_id=self.collection, filename="synthetic.pdf",
                            file_path=str(self.path)))
        ingestion_service.ingest_document(str(self.doc))
        with SessionLocal() as db:
            doc = db.get(Document, self.doc)
            self.assertEqual(doc.status.value, "ready", doc.error_code)
            self.assertEqual(doc.page_count, 1)
            chunks = db.scalars(select(Chunk).where(Chunk.document_id == self.doc)
                                .order_by(Chunk.chunk_index)).all()
            self.assertEqual([chunk.chroma_id for chunk in chunks],
                             [f"{self.doc}_p2_c{i}" for i in range(3)])
            self.assertIn(EAST, chunks[1].content)
            query = "Station East Temp (C)"
            results = retrieval_service.retrieve(self.collection, query, db)
            cards = retrieval_service.to_public(retrieval_service.build_citations(results), query)
            self.assertEqual(cards[0]["document_id"], str(self.doc))
            self.assertEqual(cards[0]["page_number"], 2)
            self.assertIn(EAST, cards[0]["excerpt"])

    def test_deletion_during_ocr(self):
        from app.core.database import SessionLocal
        from app.models import Document, Chunk
        from app.services import deletion_service, ingestion_service
        from app.utils import page_ocr
        from sqlalchemy import select
        self.register(["scan"])

        def delete(image):
            with SessionLocal() as db:
                deletion_service.request_deletion(db, self.owner, document_id=self.doc)
            return "Discard this synthetic result."

        with patch.object(page_ocr, "_recognize", side_effect=delete):
            ingestion_service.ingest_document(str(self.doc))
        with SessionLocal() as db:
            doc = db.get(Document, self.doc)
            self.assertIsNotNone(doc.delete_requested_at)
            self.assertEqual(doc.status.value, "processing")
            self.assertIsNone(db.scalar(select(Chunk.id).where(Chunk.document_id == self.doc)))


if __name__ == "__main__":
    unittest.main()
