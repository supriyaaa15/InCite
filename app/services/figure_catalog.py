"""Independent, derived figure records in the existing local Chroma store."""

from dataclasses import dataclass
from hashlib import sha256
import json
from uuid import UUID

import fitz
from chromadb.errors import InvalidCollectionException
from rank_bm25 import BM25Okapi
from sqlalchemy import select

from app.core.bm25_store import _tokenize
from app.core.chroma_client import get_chroma_client
from app.core.collection_artifacts import collection_artifact_lock
from app.core.config import settings
from app.core.database import SessionLocal
from app.core.embeddings import embed_query, get_embedder
from app.core.observability import event
from app.models.collection import Collection
from app.models.document import Document, DocumentStatus
from app.services.storage_service import storage_service
from app.utils.pdf_processing import _pdf_text_lock
from app.utils.visual_pdf import FigureRegion, figure_labels, figure_regions

VERSION = 1
MAX_FIGURES = 128
POOL = 20


class AmbiguousFigures(ValueError):
    """An explicit figure number has equally plausible matches."""


@dataclass(frozen=True)
class FigureHit:
    document_id: UUID
    page: int
    digest: str
    region: FigureRegion


def _name(collection_id):
    return f"figures_{collection_id}"


def _store(collection_id, *, create=False):
    client = get_chroma_client()
    if create:
        return client.get_or_create_collection(name=_name(collection_id), metadata={"hnsw:space": "cosine"})
    try:
        return client.get_collection(name=_name(collection_id))
    except InvalidCollectionException:
        return None


def delete_catalog(collection_id, document_id=None):
    store = _store(collection_id)
    if store is None:
        return
    if document_id is None:
        try:
            get_chroma_client().delete_collection(name=_name(collection_id))
        except InvalidCollectionException:
            pass
    else:
        where = {"document_id": str(document_id)}
        store.delete(where=where)
        if store.get(where=where, include=[], limit=1)["ids"]:
            raise RuntimeError("Chroma still contains deleted figure records")


def _active(document_id):
    return (select(Document, Collection.user_id).join(Collection, Collection.id == Document.collection_id)
            .where(Document.id == document_id, Document.status == DocumentStatus.ready,
                   Document.delete_requested_at.is_(None), Collection.delete_requested_at.is_(None)))


def _complete(store, document_id):
    return store is not None and bool(store.get(ids=[f"done-{VERSION}-{document_id}"], include=[])["ids"])


def scan_figures(data):
    """Extract descriptors without rasterizing pages or retaining image data."""
    records = []
    with fitz.open(stream=data, filetype="pdf") as pdf:
        if len(pdf) > settings.MAX_PDF_PAGES:
            raise ValueError("PDF exceeds the catalog page limit")
        for page in pdf:
            with _pdf_text_lock:
                regions = figure_regions(page, "", catalog=True)
                bounds = page.rect * page.derotation_matrix
                for region in regions:
                    box = fitz.Rect([coord / 1000 for coord in region.box])
                    context = fitz.Rect(box.x0 - 25, box.y0 - 70, box.x1 + 25, box.y1 + 20) & bounds
                    labels = page.get_text(clip=context).strip()[:1000]
                    heading = page.get_text(clip=fitz.Rect(bounds.x0, bounds.y0, bounds.x1,
                                                           bounds.y0 + 100)).strip()[:350]
                    descriptor = " ".join((region.caption, labels, heading)).strip()
                    if descriptor:
                        records.append((page.number + 1, region, descriptor))
                    if len(records) >= MAX_FIGURES:
                        return records
    return records


def index_document(document_id):
    """Publish a resumable per-document snapshot after a fresh deletion check."""
    with SessionLocal() as db:
        row = db.execute(_active(document_id)).first()
        if row is None:
            return False
        document, owner_id = row
        collection_id, path = document.collection_id, document.file_path

    with collection_artifact_lock(collection_id):
        if _complete(_store(collection_id), document_id):
            return False
        with SessionLocal() as db:
            if db.execute(_active(document_id).where(Document.file_path == path)).first() is None:
                return False
        handle, length = storage_service.open_document_pdf(owner_id, collection_id, path)
    with handle:
        if not 0 < length <= settings.max_upload_size_bytes:
            raise ValueError("Invalid PDF length")
        data = handle.read(length + 1)
    if len(data) != length:
        raise ValueError("PDF changed while reading")
    digest = sha256(data).hexdigest()
    records = scan_figures(data)
    descriptors = [descriptor for _, _, descriptor in records] + ["figure catalog completion record"]
    embeddings = get_embedder().encode(descriptors, batch_size=16).tolist()
    ids, metadata = [], []
    for page, region, _ in records:
        coords = json.dumps(region.box, separators=(",", ":"))
        key = f"{VERSION}:{document_id}:{digest}:{page}:{coords}"
        ids.append(sha256(key.encode("ascii")).hexdigest())
        metadata.append({"record": "figure", "version": VERSION, "document_id": str(document_id),
                         "page": page, "digest": digest, "box": coords, "caption": region.caption})
    with collection_artifact_lock(collection_id):
        with SessionLocal() as db:
            if db.execute(_active(document_id).where(Document.file_path == path)).first() is None:
                return False
        store = _store(collection_id, create=True)
        if _complete(store, document_id):
            return False
        store.delete(where={"document_id": str(document_id)})
        if ids:
            store.upsert(ids=ids, metadatas=metadata, documents=descriptors[:-1], embeddings=embeddings[:-1])
        store.upsert(ids=[f"done-{VERSION}-{document_id}"], documents=descriptors[-1:],
                     embeddings=embeddings[-1:],
                     metadatas=[{"record": "complete", "version": VERSION, "document_id": str(document_id)}])
    return True


def index_safely(document_id):
    try:
        return index_document(document_id)
    except Exception:
        event("figure_catalog_index_failed")
        return False


def find_figures(db, collection_id, question):
    eligible = [str(doc_id) for doc_id in db.scalars(select(Document.id).where(
        Document.collection_id == collection_id, Document.status == DocumentStatus.ready,
        Document.delete_requested_at.is_(None),
    ))]
    db.rollback()
    if not eligible:
        return []
    store = _store(collection_id)
    if store is None:
        return []
    allowed = {"document_id": {"$in": eligible}}
    complete = store.get(where={"$and": [allowed, {"record": "complete"}, {"version": VERSION}]},
                         include=["metadatas"])["metadatas"]
    if not complete:
        return []
    where = {"$and": [{"record": "figure"}, {"version": VERSION},
                     {"document_id": {"$in": [item["document_id"] for item in complete]}}]}
    rows = store.get(where=where, include=["documents", "metadatas"])
    if not rows["ids"]:
        return []
    requested = figure_labels(question)
    query_tokens = _tokenize(question)
    corpus = [_tokenize(text) for text in rows["documents"]]
    lexical = BM25Okapi(corpus).get_scores(query_tokens)
    anchors = set(query_tokens) - {"figure", "figures", "chart", "charts", "graph", "graphs",
                                   "show", "shows", "shown", "compare", "both", "diagram", "diagrams"}
    corroborated = {key for key, tokens in zip(rows["ids"], corpus) if anchors.intersection(tokens)}
    by_id = dict(zip(rows["ids"], zip(rows["metadatas"], lexical)))
    dense = store.query(query_embeddings=[embed_query(question)], where=where,
                        n_results=min(POOL, len(by_id)), include=["distances"])["ids"][0]
    keyword = sorted((key for key in by_id if by_id[key][1] > 0),
                     key=lambda key: (-by_id[key][1], key))[:POOL]
    scores = {}
    for ranked in (dense, keyword):
        for rank, key in enumerate(ranked, 1):
            if key in by_id:
                scores[key] = scores.get(key, 0) + 1 / (settings.BM25_RRF_K + rank)
    hits = []
    for key in sorted(scores, key=lambda key: (-scores[key], key)):
        item, _ = by_id[key]
        if requested and not (requested & figure_labels(item["caption"])):
            continue
        # Require lexical corroboration for unnumbered queries. Dense rank alone
        # always returns a nearest result, even for an unrelated question.
        if not requested and key not in corroborated:
            continue
        box = tuple(json.loads(item["box"]))
        if len(box) != 4 or not all(type(value) is int for value in box):
            continue
        hits.append(FigureHit(UUID(item["document_id"]), item["page"], item["digest"],
                              FigureRegion(box, item["caption"], scores[key])))
    if len(requested) == 1:
        matches = [(item, score) for item, score in by_id.values()
                   if requested & figure_labels(item["caption"])]
        if len(matches) > 1:
            best = max(score for _, score in matches)
            if sum(score == best for _, score in matches) > 1:
                raise AmbiguousFigures()
            return [hit for hit in hits if any(
                item["document_id"] == str(hit.document_id) and item["page"] == hit.page
                and tuple(json.loads(item["box"])) == hit.region.box and score == best
                for item, score in matches
            )][:1]
    return hits[:POOL]


def backfill():
    """Stream ready IDs in bounded batches. Rerun to resume or retry failures."""
    cursor = None
    failures = 0
    while True:
        with SessionLocal() as db:
            query = (select(Document.id).join(Collection, Collection.id == Document.collection_id)
                     .where(Document.status == DocumentStatus.ready, Document.delete_requested_at.is_(None),
                            Collection.delete_requested_at.is_(None)).order_by(Document.id).limit(32))
            if cursor is not None:
                query = query.where(Document.id > cursor)
            ids = list(db.scalars(query))
        if not ids:
            event("figure_catalog_backfill_completed", failures=failures)
            return failures
        for document_id in ids:
            try:
                index_document(document_id)
            except Exception:
                failures += 1
                event("figure_catalog_index_failed")
        cursor = ids[-1]


if __name__ == "__main__":
    raise SystemExit(1 if backfill() else 0)
