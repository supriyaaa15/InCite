import json

import pytest

from scripts.review_answers import main


def saved_case(**changes):
    return {
        "case_id": "synthetic-1",
        "question": "What color is the marker?",
        "reference_answer": "The marker is blue.",
        "generated_answer": "It is blue.",
        "evidence": [
            {"chunk_id": "chunk-1", "document_name": "fixture.pdf", "page_number": 3,
             "text": "  The marker is blue.\n"},
        ],
        "citations": [
            {"document_name": "fixture.pdf", "page_number": 3, "excerpt": "The marker is blue.", "score": 0.9},
        ],
        "model": {"name": "synthetic-model", "provider": "test"},
        **changes,
    }


def write_cases(tmp_path, *cases):
    path = tmp_path / "cases.json"
    path.write_text(json.dumps({"cases": cases}), encoding="utf-8")
    return path


def test_summarizes_attribution_alongside_legacy_records(tmp_path, capsys):
    trace = {
        "prompt_sources": {"S1": "chunk-1"},
        "emitted": ["S1", "S9", None, "S1"],
        "accepted": ["S1"], "rejected": ["S9", None], "duplicates": ["S1"], "missing": False,
    }
    missing = {**trace, "emitted": [], "accepted": [], "rejected": [], "duplicates": [], "missing": True}
    path = write_cases(
        tmp_path, saved_case(attribution=trace), saved_case(case_id="legacy"),
        saved_case(case_id="missing", citations=[], attribution=missing),
    )
    assert main([str(path)]) == 0
    assert "Attribution traces: 2. Unavailable: 1. Rejected: 2 / 4 emitted. Duplicates: 1." in capsys.readouterr().out


def test_rejects_attribution_that_does_not_match_displayed_cards(tmp_path, capsys):
    trace = {
        "prompt_sources": {"S1": "chunk-1"},
        "emitted": [], "accepted": [], "rejected": [], "duplicates": [], "missing": True,
    }
    assert main([str(write_cases(tmp_path, saved_case(attribution=trace)))]) == 1
    assert "attribution and displayed citations disagree" in capsys.readouterr().err


def test_summarizes_only_recorded_judgments_without_echoing_private_text(tmp_path, capsys):
    review = {
        "correctness": {"grade": "pass", "notes": "Matches the reference."},
        "faithfulness": {"grade": "pass", "notes": "Evidence contains the fact."},
        "citation_support": {"grade": "fail", "notes": "The captured card has the wrong page."},
        "citation_coverage": {"grade": "fail", "notes": "No card identifies the right page."},
        "appropriate_refusal": {"grade": "uncertain", "notes": "Check reviewer guidance."},
    }
    bad_card = {"document_name": "fixture.pdf", "page_number": 4, "excerpt": "The marker is blue."}
    path = write_cases(
        tmp_path, saved_case(review=review, citations=[bad_card]),
        saved_case(case_id="synthetic-2", evidence=[], citations=[], model=None, generated_answer=""),
    )
    before = path.read_bytes()

    assert main([str(path)]) == 0
    output = capsys.readouterr()
    assert output.err == ""
    assert "Cases: 2. All five judgments recorded: 1." in output.out
    assert "Cases with pending judgments (1-based rows): 2" in output.out
    assert "correctness: pass=1, fail=0, uncertain=0, pending=1" in output.out
    assert "citation_support: pass=0, fail=1, uncertain=0, pending=1" in output.out
    assert "appropriate_refusal: pass=0, fail=0, uncertain=1, pending=1" in output.out
    assert "The marker is blue." not in output.out
    assert "Matches the reference." not in output.out
    assert path.read_bytes() == before


@pytest.mark.parametrize("field", ["question", "reference_answer", "evidence", "generated_answer", "citations"])
def test_requires_an_explicit_capture_for_each_field(tmp_path, capsys, field):
    case = saved_case()
    del case[field]

    assert main([str(write_cases(tmp_path, case))]) == 1
    assert f"cases.1.{field}: Field required" in capsys.readouterr().err


@pytest.mark.parametrize(("changes", "location"), [
    ({"question": " \n"}, "cases.1.question"),
    ({"evidence": [{"document_name": "test.pdf", "page_number": True, "text": "Synthetic"}]},
     "cases.1.evidence.1.page_number"),
    ({"citations": [{"document_name": "test.pdf", "page_number": 0, "excerpt": "Synthetic"}]},
     "cases.1.citations.1.page_number"),
    ({"review": {"correctness": {"grade": "yes", "notes": "Synthetic"}}}, "cases.1.review.correctness.grade"),
    ({"review": {"correctness": {"grade": "pass"}}}, "cases.1.review.correctness.notes"),
    ({"model": {"name": 42}}, "cases.1.model.name"),
])
def test_malformed_values_are_reported_by_location(tmp_path, capsys, changes, location):
    assert main([str(write_cases(tmp_path, saved_case(**changes)))]) == 1
    assert location in capsys.readouterr().err


def test_conflicting_duplicate_case_and_evidence_ids_fail(tmp_path, capsys):
    case = saved_case()
    duplicate = dict(case["evidence"][0], page_number=7, text="Different evidence.")
    case["evidence"].append(duplicate)
    path = write_cases(tmp_path, case, saved_case(question="A different question?"))

    assert main([str(path)]) == 1
    assert capsys.readouterr().err.splitlines() == [
        "Case 1: duplicate evidence chunk_id.",
        "Case 2: duplicate case_id.",
    ]


@pytest.mark.parametrize(("content", "diagnostic"), [
    ("{", "Invalid JSON at line"),
    ('{"grade":"pass","grade":"fail"}', "duplicate field"),
    ('{"cases":NaN}', "non-finite number"),
    ('{"cases":[]}', "cases: List should have at least 1 item"),
])
def test_invalid_json_or_empty_batch(tmp_path, capsys, content, diagnostic):
    path = tmp_path / "cases.json"
    path.write_text(content, encoding="utf-8")
    assert main([str(path)]) == 1
    assert diagnostic in capsys.readouterr().err


def test_validation_diagnostics_do_not_echo_unknown_keys_or_invalid_values(tmp_path, capsys):
    path = write_cases(tmp_path, saved_case(model={"name": ["private-value"], "private-key": "private-value"}))
    assert main([str(path)]) == 1
    diagnostic = capsys.readouterr().err
    assert "cases.1.model.name:" in diagnostic
    assert "private-" not in diagnostic


def test_missing_file(tmp_path, capsys):
    assert main([str(tmp_path / "private-filename.json")]) == 2
    assert capsys.readouterr().err.strip() == "Could not read the saved cases as a UTF-8 file."
