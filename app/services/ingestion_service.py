"""
Background ingestion service.

Runs as a FastAPI BackgroundTask, so the HTTP response has already been sent
by the time this executes.  Uses its own DB session (SessionLocal) because
the request-scoped session from get_db() is already closed.

Processing lifecycle
--------------------
An active document can finish as `ready` or `failed`. A recorded deletion
request cancels further SQL writes and leaves existing artifacts for cleanup.

Exception hierarchy caught (in order):
1. UploadValidationError — raised by secondary checks inside iter_pages,
   e.g. if a page raises mid-stream.  Uses the error's own code/message.
2. MemoryError — Python-catchable OOM.  Maps to RESOURCE_LIMIT.
3. Exception — any other unexpected error.  Maps to INTERNAL_ERROR.

Note on OOMKilled / SIGKILL:
   Infrastructure-level kills (Kubernetes OOMKilled, exit code 137, SIGKILL)
   terminate the worker process before Python exception handling can execute.
   These cannot be caught here.  The document will remain in `processing`
   status until the operator resolves the infrastructure issue or implements
   an external watchdog / timeout sweep.

Cleanup on failure
------------------
After marking an active document failed, best-effort cleanup removes any
partial Chroma and SQL chunks. Errors are logged.

Logging
-------
Each ingestion attempt logs an operation ID, outcome, and elapsed time.
Events use safe failure codes and omit filenames, document contents, and
exception details.
"""

import time
import uuid

from app.core.observability import elapsed_ms, event
from app.core.chroma_client import get_collection_store, get_existing_collection_store
from app.core.collection_artifacts import collection_artifact_lock
from app.core.config import settings
from app.core.database import SessionLocal
from app.core.embeddings import get_embedder
from app.models.document import Document, DocumentStatus
from app.repositories import chunk_repository, document_repository
from app.utils.pdf_processing import chunk_text, iter_pages
from app.utils.upload_errors import UploadErrorCode, UploadValidationError


BATCH_SIZE = 32


class IngestionCancelled(Exception):
    """The document or collection stopped accepting ingestion writes."""


def _require_processing(db, document_id):
    document = document_repository.get_by_id(db, document_id)
    if document is None or document.status != DocumentStatus.processing:
        raise IngestionCancelled()


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _flush_batch(db, document, batch: list[dict], embedder):
    texts = [c["content"] for c in batch]


    # -------- Embeddings --------
    t0 = time.perf_counter()
    embeddings = embedder.encode(texts).tolist()
    embedding_time = time.perf_counter() - t0

    # -------- Chroma --------
    batch_ids = [
        f"{document.id}_p{c['page_number']}_c{c['chunk_index']}"
        for c in batch
    ]

    batch_metadatas = [
        {
            "document_id": str(document.id),
            "document_name": document.filename,   # Phase 4: stored here so retrieval
            "page_number": c["page_number"],       # never needs a Postgres round-trip
            "chunk_index": c["chunk_index"],       # just to resolve the filename.
        }
        for c in batch
    ]

    batch_rows = [
        {
            "document_id": document.id,
            "page_number": c["page_number"],
            "chunk_index": c["chunk_index"],
            "content": c["content"],
            "chroma_id": chroma_id,
        }
        for c, chroma_id in zip(batch, batch_ids)
    ]

    with collection_artifact_lock(document.collection_id):
        _require_processing(db, document.id)
        db.rollback()  # End the read transaction before creating or writing Chroma.
        t0 = time.perf_counter()
        store = get_collection_store(str(document.collection_id))
        store.upsert(ids=batch_ids, embeddings=embeddings, documents=texts, metadatas=batch_metadatas)
        chroma_upsert_time = time.perf_counter() - t0

        t0 = time.perf_counter()
        if document_repository.lock_processing(db, document.id, document.collection_id) is None:
            raise IngestionCancelled()
        chunk_repository.bulk_create(db, batch_rows)
        postgres_insert_time = time.perf_counter() - t0

    return embedding_time, chroma_upsert_time, postgres_insert_time


def _cleanup_partial_data(db, document: Document) -> None:
    """
    Delete any chunks already written for this document from both Chroma and
    Postgres.  Called when ingestion fails mid-way to prevent partial/corrupt
    embeddings from poisoning future retrieval results.

    Errors inside cleanup are logged and suppressed — the caller is already
    handling a failure and must always mark the document as failed regardless
    of whether cleanup succeeds.
    """
    # --- Chroma ---
    try:
        with collection_artifact_lock(document.collection_id):
            store = get_existing_collection_store(str(document.collection_id))
            if store is not None:
                store.delete(where={"document_id": str(document.id)})
    except Exception:
        event("ingestion_partial_cleanup_failed", dependency="chroma")

    # --- Postgres ---
    try:
        chunk_repository.delete_by_document(db, document.id)
        db.commit()
    except Exception:
        event("ingestion_partial_cleanup_failed", dependency="postgres")
        try:
            db.rollback()
        except Exception:
            pass


def _mark_failed(
    db,
    document: Document | None,
    error_code: UploadErrorCode,
    user_message: str,
) -> None:
    """
    Persist failure for active processing rows before cleaning partial data.
    """
    if document is None:
        return  # deleted before ingestion ran — nothing to do

    try:
        marked_failed = document_repository.finish_processing(
            db,
            document,
            DocumentStatus.failed,
            error_code=error_code.value,
            error_message=user_message,
        )
    except Exception:
        db.rollback()
        event("ingestion_status_write_failed")
        return
    if marked_failed:
        _cleanup_partial_data(db, document)


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def ingest_document(document_id: str) -> None:
    """
    Runs as a FastAPI background task, AFTER the upload response has already
    been sent to the client.

    On success: document status → ready, page_count set, chunks stored in
    both Postgres (metadata) and Chroma (vectors).

    On failure: document status → failed, error_code and error_message stored,
    partial data cleaned up.
    """
    operation_id = uuid.uuid4().hex
    outcome = "failed"
    error_code = None
    timings = {}

    db = SessionLocal()
    document: Document | None = None
    page_iter = None
    total_start = time.perf_counter()

    try:
        document = document_repository.get_by_id(db, uuid.UUID(document_id))
        if document is None or document.status != DocumentStatus.processing:
            outcome = "skipped"
            return
        # Keep a loaded snapshot for file access even if cleanup
        # later removes the row. Mutating steps always reload under their guard.
        db.expunge(document)
        db.rollback()

        # ------------------------------------------------------------------
        # Processing pipeline
        # ------------------------------------------------------------------
        pdf_loading_time = 0.0
        chunking_time = 0.0
        embedding_time = 0.0
        chroma_upsert_time = 0.0
        postgres_insert_time = 0.0
        page_count = 0
        chunk_count = 0
        batch_buffer: list[dict] = []
        embedder = None

        page_iter = iter_pages(document.file_path)
        while True:
            t0 = time.perf_counter()
            try:
                page_number, page_text = next(page_iter)
            except StopIteration:
                pdf_loading_time += time.perf_counter() - t0
                break
            pdf_loading_time += time.perf_counter() - t0

            t0 = time.perf_counter()
            page_chunks = chunk_text(page_text, settings.CHUNK_SIZE, settings.CHUNK_OVERLAP)
            chunking_time += time.perf_counter() - t0

            page_count += 1
            for chunk_index, content in enumerate(page_chunks):
                chunk_count += 1
                batch_buffer.append(
                    {"page_number": page_number, "chunk_index": chunk_index, "content": content}
                )

                while len(batch_buffer) >= BATCH_SIZE:
                    current_batch = batch_buffer[:BATCH_SIZE]
                    del batch_buffer[:BATCH_SIZE]

                    if embedder is None:
                        embedder = get_embedder()

                    be, bc, bp = _flush_batch(
                        db, document, current_batch, embedder
                    )
                    embedding_time += be
                    chroma_upsert_time += bc
                    postgres_insert_time += bp

        if chunk_count == 0:
            # The file passed pre-flight validation but yielded no chunks —
            # this can happen with a PDF whose pages are all whitespace.
            error_code = UploadErrorCode.NO_EXTRACTABLE_TEXT.value
            _mark_failed(
                db,
                document,
                UploadErrorCode.NO_EXTRACTABLE_TEXT,
                "This PDF contains only scanned images. OCR is not currently supported.",
            )
            return


        # Flush any remaining batch
        if batch_buffer:
            if embedder is None:
                embedder = get_embedder()

            be, bc, bp = _flush_batch(
                db, document, batch_buffer, embedder
            )
            embedding_time += be
            chroma_upsert_time += bc
            postgres_insert_time += bp


        # ------------------------------------------------------------------
        # Success
        # ------------------------------------------------------------------
        stage_start = time.perf_counter()
        if not document_repository.finish_processing(
            db, document, DocumentStatus.ready, page_count=page_count
        ):
            raise IngestionCancelled()
        status_update_time = time.perf_counter() - stage_start

        # Invalidate BM25 cache so the next retrieve() rebuilds from the
        # updated Chroma collection that now includes the new chunks.
        from app.core import bm25_store
        bm25_store.invalidate(str(document.collection_id))

        outcome = "ready"
        timings = {
            "pdf_ms": round(pdf_loading_time * 1000, 2),
            "chunking_ms": round(chunking_time * 1000, 2),
            "embedding_ms": round(embedding_time * 1000, 2),
            "chroma_ms": round(chroma_upsert_time * 1000, 2),
            "postgres_ms": round(postgres_insert_time * 1000, 2),
            "status_ms": round(status_update_time * 1000, 2),
            "pages": page_count, "chunks": chunk_count,
        }

    # ------------------------------------------------------------------
    # Structured failure handling
    # ------------------------------------------------------------------
    except IngestionCancelled:
        db.rollback()
        outcome = "cancelled"

    except UploadValidationError as exc:
        error_code = exc.error_code.value
        db.rollback()
        _mark_failed(db, document, exc.error_code, exc.user_message)
        # Partial Chroma data was cleaned up by _mark_failed → invalidate
        # the BM25 cache so stale chunks aren't served.
        from app.core import bm25_store
        if document is not None:
            bm25_store.invalidate(str(document.collection_id))

    except MemoryError:
        # Python-catchable OOM.  Infrastructure-level OOMKilled (SIGKILL /
        # exit 137) cannot be caught — the process is already dead by then.
        error_code = UploadErrorCode.RESOURCE_LIMIT.value
        db.rollback()
        _mark_failed(
            db,
            document,
            UploadErrorCode.RESOURCE_LIMIT,
            "Processing could not complete due to resource constraints. "
            "Please try again or upload a smaller document.",
        )
        from app.core import bm25_store
        if document is not None:
            bm25_store.invalidate(str(document.collection_id))

    except Exception:
        error_code = UploadErrorCode.INTERNAL_ERROR.value
        db.rollback()
        _mark_failed(
            db,
            document,
            UploadErrorCode.INTERNAL_ERROR,
            "An unexpected error occurred while processing your document. "
            "Please try again. If the problem persists, contact support.",
        )
        from app.core import bm25_store
        if document is not None:
            bm25_store.invalidate(str(document.collection_id))

    finally:
        try:
            if page_iter is not None:
                page_iter.close()
        finally:
            try:
                db.close()
            finally:
                event("ingestion_completed", operation_id=operation_id, outcome=outcome,
                      error_code=error_code, elapsed_ms=elapsed_ms(total_start), **timings)
