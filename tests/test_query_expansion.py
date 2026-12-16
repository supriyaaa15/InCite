from unittest.mock import Mock
from uuid import uuid4

import pytest

from app.core import bm25_store
from app.core.retrieved_chunk import RetrievedChunk
from app.core.terminology import build_terminology
from app.services import retrieval_service as search
from app.services.query_processing import rewrite_for_retrieval


def index_for(*entries):
    corpus, ids, metadata = [], [], []
    for source, text in entries:
        corpus.append(text)
        ids.append(f"{source}_p1_c0")
        metadata.append(dict(document_id=str(source), page_number=1, chunk_index=0))
    return build_terminology(corpus, ids, metadata)


@pytest.mark.parametrize(("query", "expected"), [
    ("How does VCA work without 12 V?", "How does variable control assembly work without 12 V?"),
    ("How does variable control assembly work without 12 V?", "How does VCA work without 12 V?"),
])
def test_explicit_relationship_in_both_directions(query, expected):
    source = uuid4()
    index = index_for((source, "VCA (Variable Control Assembly) regulates output."))
    matches, reason = index.match(query)
    assert reason is None
    assert search._resolve_expansion(query, matches, {source}) == (expected, None)


@pytest.mark.parametrize("query", [
    'How does "VCA" work?', "How does 'VCA' work?", 'How does "VCA work?',
    "How does VCA-12 work?", "How does XY work?", "How does ‘VCA’ work?", "VCA " + "x" * 512,
])
def test_unsupported_or_protected_spans_do_not_match(query):
    index = index_for((uuid4(), "Variable Control Assembly (VCA) regulates output."))
    assert not index.match(query)[0]


def test_ambiguity_depends_on_current_eligible_definitions():
    ready, stale = uuid4(), uuid4()
    index = index_for((ready, "Variable Control Assembly (VCA)."), (stale, "Voltage Check Array (VCA)."))
    matches, _ = index.match("How does VCA work?")
    assert search._resolve_expansion("How does VCA work?", matches, {ready, stale}) == (None, "ambiguous_definition")
    assert search._resolve_expansion("How does VCA work?", matches, {ready})[0] == "How does variable control assembly work?"
    assert search._resolve_expansion("How does VCA work?", matches, set())[0] is None


def test_duplicate_expansion_is_rejected():
    source = uuid4()
    # Defensive guard even if a malformed terminology entry bypasses extraction.
    from app.core.terminology import Expansion
    match = Expansion(0, 3, None, {"VCA": {"vca": {source}}})
    assert match.resolve("VCA", {source}) == (None, "duplicate_query")


def test_contextual_rewrite_then_expansion():
    query = rewrite_for_retrieval("How does it work without a timer?", ["What is VCA?"])
    source = uuid4()
    index = index_for((source, "Variable Control Assembly (VCA)."))
    matches, _ = index.match(query)
    assert search._resolve_expansion(query, matches, {source})[0] == "How does variable control assembly work without a timer?"


def test_empty_over_limit_and_malformed_snapshot(monkeypatch):
    from app.core import terminology
    assert not index_for((uuid4(), "VCA (Unrelated words here).")).definitions
    source = uuid4()
    assert not build_terminology(["Variable Control Assembly (VCA)"], ["wrong"], [
        {"document_id": str(source), "page_number": 1, "chunk_index": 0},
    ]).definitions
    monkeypatch.setattr(terminology, "_MAX_CHUNKS", 1)
    assert index_for((source, "Variable Control Assembly (VCA)."), (uuid4(), "Other.")) is None


def passage(source=None, score=.02):
    return RetrievedChunk(page_content="Evidentiary text", metadata={
        "document_id": str(source or uuid4()), "document_name": "stale.pdf",
        "page_number": 1, "chunk_index": 0,
    }), score


def test_fusion_is_deterministic_deduplicates_and_keeps_native_scores():
    primary = [passage() for _ in range(5)]
    extra = [passage(), passage(), (primary[3][0], .04), primary[3]]
    fused, unique = search._fuse_queries(primary, extra, 5)
    assert search._fuse_queries(primary, extra, 5) == (fused, unique)
    assert unique == 7
    assert len(fused) == 5
    assert sum(item not in primary for item in fused) == 1
    assert primary[3] in fused
    assert (primary[3][0], .04) not in fused


@pytest.fixture
def route(monkeypatch):
    collection, source = uuid4(), uuid4()
    primary, extra = passage(), passage()
    snapshot = Mock(terminology=index_for((source, "Variable Control Assembly (VCA).")))
    cached = Mock(return_value=snapshot)
    names = {source: "term.pdf", search._document_uuid(primary[0].metadata["document_id"]): "primary.pdf",
             search._document_uuid(extra[0].metadata["document_id"]): "extra.pdf"}

    def retrieve(collection_id, query, db, *, top_k, report):
        assert collection_id == collection and top_k == 5
        report({"outcome": "ok"})
        return [primary] if query == "How does VCA work?" else [extra]

    monkeypatch.setattr(search.settings, "RETRIEVAL_MODE", "hybrid")
    monkeypatch.setattr(bm25_store, "get_cached_index", cached)
    monkeypatch.setattr(search.document_repository, "get_ready_document_names",
                        lambda db, collection_id, ids: {key: names[key] for key in ids if key in names})
    retrieval = Mock(side_effect=retrieve)
    monkeypatch.setattr(search, "retrieve", retrieval)
    report = Mock()

    def run():
        return search.retrieve_with_expansion(collection, "How does VCA work?", object(), 5, report=report)

    return run, retrieval, report, cached, names, source, primary, extra


def test_missing_eligible_terminology_returns_original_ranking(route):
    run, retrieval, report, _, names, source, primary, _ = route
    del names[source]
    assert run() == [primary]
    assert retrieval.call_count == 1
    assert report.call_args.args[0]["fallback"] == "no_eligible_definition"


def test_optional_failure_retains_primary_and_primary_failure_propagates(route):
    run, retrieval, report, _, _, _, primary, _ = route
    get = retrieval.side_effect

    def fail_secondary(collection, query, db, **kwargs):
        if "assembly" in query:
            raise search.RetrievalUnavailable("chroma")
        return get(collection, query, db, **kwargs)

    retrieval.side_effect = fail_secondary
    assert run() == [primary]
    assert report.call_args.args[0]["fallback"] == "expanded_search_unavailable"
    assert retrieval.call_count == 2
    retrieval.side_effect = search.RetrievalUnavailable("chroma")
    with pytest.raises(search.RetrievalUnavailable):
        run()


def test_invalidated_snapshot_discards_secondary(route):
    run, retrieval, report, cached, _, _, primary, _ = route
    cached.side_effect = [cached.return_value, cached.return_value, None]
    assert run() == [primary]
    assert retrieval.call_count == 2
    assert report.call_args.args[0]["fallback"] == "definition_changed"


def test_rechecks_definition_and_evidence_after_optional_search(route):
    run, retrieval, _, _, names, source, primary, extra = route
    get = retrieval.side_effect

    def remove_after_second_search(collection, query, db, **kwargs):
        rows = get(collection, query, db, **kwargs)
        if "assembly" in query:
            del names[source]
            del names[search._document_uuid(extra[0].metadata["document_id"])]
        return rows

    retrieval.side_effect = remove_after_second_search
    assert run() == [primary]


def test_reranker_path_keeps_one_unchanged_search(monkeypatch, route):
    run, retrieval, report, _, _, _, primary, _ = route
    monkeypatch.setattr(search.settings, "RETRIEVAL_MODE", "hybrid_rerank")
    assert run() == [primary]
    assert retrieval.call_count == 1
    assert report.call_args.args[0]["queries"] == 1


def test_bm25_invalidation_rebuilds_terminology(monkeypatch):
    monkeypatch.setattr(search.settings, "QUERY_EXPANSION_ENABLED", True)
    collection, source = uuid4(), uuid4()
    store = Mock()
    store.get.return_value = {
        "ids": [f"{source}_p1_c0"],
        "documents": ["Variable Control Assembly (VCA)."],
        "metadatas": [{"document_id": str(source), "page_number": 1, "chunk_index": 0}],
    }
    try:
        old = bm25_store.get_index(collection, store)
        assert old.terminology.match("What is VCA?")[0]
        store.get.return_value["documents"] = ["A plain document."]
        assert bm25_store.get_index(collection, store) is old
        bm25_store.invalidate(collection)
        assert bm25_store.get_cached_index(collection) is None
        assert not bm25_store.get_index(collection, store).terminology.match("What is VCA?")[0]
    finally:
        bm25_store.invalidate(collection)
