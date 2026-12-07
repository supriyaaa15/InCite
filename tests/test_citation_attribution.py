import pytest

from app.services.chat_service import AnswerWithReasoning, _validate_source_ids


@pytest.fixture
def prompt_sources():
    first = {"document_id": "synthetic", "page_number": 7, "chunk_index": 0}
    return {
        "S1": first,
        "S2": {**first, "chunk_index": 1},
        "S3": {**first, "page_number": 8},
        "S4": {**first, "page_number": 9},
        "S5": {**first, "page_number": 10},
        "S6": first,
    }


@pytest.mark.parametrize("fields,accepted,rejected,duplicates", [
    ({"used_source_ids": ["S2"]}, ["S2"], [], []),
    ({"used_source_ids": ["S3", "S1"]}, ["S3", "S1"], [], []),
    ({"used_source_ids": ["S1", "S2", "S3", "S4", "S5"]}, ["S1", "S2", "S3", "S4", "S5"], [], []),
    ({"used_source_ids": ["S1", "S1", "S6", "S2", "S9", 1, "private text"]},
     ["S1", "S2"], ["S9", None, None], ["S1", "S6"]),
    ({"used_source_ids": ["S9"]}, [], ["S9"], []),
    ({}, [], [], []),
    ({"used_source_ids": []}, [], [], []),
    ({"used_source_ids": "S1"}, [], [None], []),
    ({"used_source_ids": {"id": "S1"}}, [], [None], []),
])
def test_validates_selections_without_discarding_answer(prompt_sources, fields, accepted, rejected, duplicates):
    result = AnswerWithReasoning(answer="Readable answer.", has_supported_answer=True, **fields)
    selected, trace = _validate_source_ids(prompt_sources, result.used_source_ids, result.has_supported_answer)
    assert result.answer == "Readable answer."
    assert selected == [prompt_sources[ref] for ref in accepted]
    assert trace["accepted"] == accepted
    assert trace["rejected"] == rejected
    assert trace["duplicates"] == duplicates
    assert trace["missing"] is (not accepted)
    assert trace["prompt_sources"]["S2"] == "synthetic_p7_c1"


def test_support_gate_applies_even_with_a_valid_source_id(prompt_sources):
    selected, trace = _validate_source_ids(prompt_sources, ["S1"], False)
    assert selected == []
    assert trace["emitted"] == ["S1"]
    assert trace["accepted"] == []
    assert trace["missing"] is False
