"""Run the frozen synthetic pilot in an isolated process with a local MiniLM snapshot."""

import json
import tempfile
from pathlib import Path
from time import perf_counter
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.chroma_client import get_chroma_client, get_collection_store
from app.core.config import settings
from app.core.embeddings import get_embedder
from app.models import Base, Collection, Document, User
from app.models.document import DocumentStatus
from app.services import retrieval_service
from app.services.query_processing import rewrite_for_retrieval
from benchmark_retrieval_chunk import _binary_metrics, _checked_retrieve, _ranked_chunk_ids


def compare(db, collection_id, cases, chunk_ids):
    # Warm the model and collection index before timing either arm.
    _checked_retrieve(retrieval_service, collection_id, "warmup", db, "hybrid", 5)
    for index, case in enumerate(cases):
        question = case["question"]
        started = perf_counter()
        rewritten = rewrite_for_retrieval(question, case["history"])
        processing_ms = (perf_counter() - started) * 1000
        arms = {"original": question, "rewritten": rewritten}
        output = {}
        # Alternate execution order to reduce warm-cache bias.
        order = tuple(arms) if index % 2 == 0 else tuple(reversed(arms))
        evidence = [{chunk_ids[name] for name in group} for group in case["essential"]]
        expected_ids = set().union(*evidence)
        for arm in order:
            started = perf_counter()
            passages, _ = _checked_retrieve(retrieval_service, collection_id, arms[arm], db, "hybrid", 5)
            retrieval_ms = (perf_counter() - started) * 1000
            ranked = _ranked_chunk_ids(passages, retrieval_service.build_citations(passages))
            metrics = _binary_metrics(ranked, expected_ids) if expected_ids else None
            output[arm] = {
                "ranked": ranked,
                "metrics": metrics,
                "essential_covered": sum(bool(group.intersection(ranked)) for group in evidence) if evidence else None,
                "retrieval_ms": round(retrieval_ms, 3),
                "calls": 1,
            }
        print(json.dumps({
            "id": case["id"], "category": case["category"], "question": question, "actual": rewritten,
            "expected": case["expected"] or question, "processing_ms": round(processing_ms, 3),
            "essential_total": len(evidence), **output,
        }), flush=True)


def main(fixture_path=None, compare_cases=compare):
    fixture_path = fixture_path or Path(__file__).with_name("query_rewriting_pilot.json")
    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
    if not settings.EMBEDDING_OFFLINE:
        raise SystemExit("Set EMBEDDING_OFFLINE=true and point at the verified local snapshot.")
    settings.RETRIEVAL_MODE = "hybrid"
    with tempfile.TemporaryDirectory(prefix="query-rewriting-") as index_path:
        settings.CHROMA_PERSIST_PATH = index_path
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine, tables=[User.__table__, Collection.__table__, Document.__table__])
        with Session(engine) as db:
            user_id, collection_id = uuid5(NAMESPACE_URL, "pilot/user"), uuid5(NAMESPACE_URL, "pilot/collection")
            db.add(User(id=user_id, email="pilot@example.test", hashed_password="unused"))
            db.add(Collection(id=collection_id, user_id=user_id, name="Synthetic pilot"))
            texts = fixture["corpus"]
            ids, metadata = {}, []
            for name in texts:
                document_id = uuid5(NAMESPACE_URL, f"pilot/document/{name}")
                filename = f"{name}.pdf"
                ids[name] = f"{document_id}_p1_c0"
                db.add(Document(id=document_id, collection_id=collection_id, filename=filename,
                                file_path=filename, status=DocumentStatus.ready, page_count=1))
                metadata.append({"document_id": str(document_id), "document_name": filename,
                                 "page_number": 1, "chunk_index": 0})
            db.commit()
            embeddings = get_embedder().encode(list(texts.values())).tolist()
            get_collection_store(str(collection_id)).add(
                ids=list(ids.values()), documents=list(texts.values()), embeddings=embeddings, metadatas=metadata,
            )
            compare_cases(db, collection_id, fixture["cases"], ids)
        get_chroma_client.cache_clear()
        engine.dispose()


if __name__ == "__main__":
    main()
