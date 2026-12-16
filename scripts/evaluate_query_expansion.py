"""Compare the frozen synthetic terminology pilot without calling a provider."""

import json
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

from app.core.config import settings
from app.services import retrieval_service as search
from app.services.query_processing import rewrite_for_retrieval
from benchmark_retrieval_chunk import _binary_metrics, _checked_retrieve, _ranked_chunk_ids
from evaluate_query_rewriting import main


def compare(db, collection_id, cases, ids):
    _checked_retrieve(search, collection_id, "warmup", db, "hybrid", 5)
    for index, case in enumerate(cases):
        query = rewrite_for_retrieval(case["question"], case["history"])
        output = {}
        groups = [{ids[name] for name in group} for group in case["essential"]]
        expected = set().union(*groups)
        for arm in (("baseline", "expansion") if index % 2 == 0 else ("expansion", "baseline")):
            diagnostics = []
            started = perf_counter()
            if arm == "baseline":
                passages, _ = _checked_retrieve(search, collection_id, query, db, "hybrid", 5)
                actual = None
            else:
                with patch.object(search, "retrieve", wraps=search.retrieve) as retrieve:
                    passages = search.retrieve_with_expansion(collection_id, query, db, 5, report=diagnostics.append)
                actual = retrieve.call_args_list[1].args[1] if retrieve.call_count > 1 else None
                assert retrieve.call_count == diagnostics[0]["queries"]
            total_ms = round((perf_counter() - started) * 1000, 3)
            ranked = _ranked_chunk_ids(passages, search.build_citations(passages))
            output[arm] = {
                "ranked": ranked, "actual_expansion": actual, "total_ms": total_ms,
                "metrics": _binary_metrics(ranked, expected) if expected else None,
                "essential": sum(bool(group.intersection(ranked)) for group in groups) if groups else None,
                **(diagnostics[0] if diagnostics else {"queries": 1, "retrieval_ms": total_ms}),
            }
        print(json.dumps({
            "id": case["id"], "category": case["category"], "primary_query": query,
            "expected_expansion": case["expansion"], "essential_total": len(groups), **output,
        }), flush=True)


if __name__ == "__main__":
    settings.QUERY_EXPANSION_ENABLED = True
    main(Path(__file__).with_name("query_expansion_pilot.json"), compare)
