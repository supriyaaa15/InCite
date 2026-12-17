from collections import Counter
from copy import deepcopy
import json
from pathlib import Path
import re
import subprocess
import sys
from types import SimpleNamespace

import pytest

from app.services.answer_verification import _make_request, segment_answer
from scripts.score_answer_verification import read_json, score, validate_gold


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "scripts" / "answer_verification_pilot.json"
WORKSHEET = ROOT / "docs" / "answer-verification-review-worksheet.md"


@pytest.fixture
def data():
    gold, digest = read_json(FIXTURE)
    rows = []
    for case in gold["cases"]:
        predictions, mapping = [], {}
        for i, claim in enumerate(case["claims"], 1):
            pid = f"C{i}"
            option = claim["evidence_options"][0]
            predictions.append({
                "claim_id": pid, "label": claim["label"], "claim_text": claim["claim"],
                "supporting_source_ids": list(option["support"]),
                "contradicting_source_ids": list(option["contradict"]),
            })
            mapping[pid] = claim["claim_id"]
        rows.append({"case_id": case["case_id"], "status": "assessed", "claims": predictions, "mapping": mapping})
    return gold, {"record_type": "fabricated_test", "gold_sha256": digest, "cases": rows}, digest


def test_frozen_distribution_worksheet_and_production_input_gate(data):
    gold, _, _ = data
    cases = validate_gold(gold, fabricated=True)
    assert gold["state"] == "frozen"
    assert list(cases) == [f"SEM{i:02d}" for i in range(1, 28)]
    assert Counter(c["category"] for c in cases.values()) == {
        "fully_supported": 4, "mixed_support": 3, "partially_supported": 3, "contradicted": 3, "insufficient_evidence": 3,
        "numerical_unit_error": 2, "negation_qualifier_error": 2, "multi_passage": 2,
        "conflicting_evidence": 1, "prompt_injection": 2, "multiple_claim_omission": 2,
    }
    worksheet = WORKSHEET.read_text(encoding="utf-8")
    batches = re.split(r"^## Batch \d+$", worksheet, flags=re.M)[1:]
    assert [len(re.findall(r"^### SEM\d+", batch, re.M)) for batch in batches] == [6] * 4 + [3]
    assert Counter(c["review_decision"] for c in cases.values()) == {
        "approved_unchanged": 20, "approved_with_corrections": 7,
    }
    assert all(c["review_status"] == "confirmed" for c in cases.values())
    labels = Counter(q["label"] for c in cases.values() for q in c["claims"])
    assert labels == {"supported": 13, "partially_supported": 3, "contradicted": 9, "insufficient_evidence": 10}
    assert {case_id for case_id, c in cases.items() if any(q["joint_required"] for q in c["claims"])} == {
        "SEM18", "SEM20",
    }
    for case in cases.values():
        assert [q["claim_id"] for q in case["claims"]] == [
            f"G{i}" for i in range(1, len(case["claims"]) + 1)
        ]
        snapshot = SimpleNamespace(passages=[
            (SimpleNamespace(source_id=sid), body) for sid, body in case["evidence"].items()
        ])
        prompt, schema = _make_request(segment_answer(case["answer"]), snapshot)
        encoded = json.loads(prompt.split("\nData:\n", 1)[1])
        assert {p["source_id"]: p["text"] for p in encoded["passages"]} == case["evidence"]
        assert encoded["segments"] == [
            {"segment_id": segment.segment_id, "text": segment.text}
            for segment in segment_answer(case["answer"])
        ]
        assert schema["type"] == "json_schema"
        assert schema["json_schema"]["strict"] is True
        assert case["case_id"] in worksheet
        assert all(p in worksheet for p in case["evidence"].values())
        assert all(claim["reason"] in worksheet for claim in case["claims"])


def test_perfect_fabricated_predictions(data):
    report = score(*data, fabricated=True)
    assert report["record_type"] == "fabricated_test"
    assert report["pilot_passed"] is None
    assert report["end_to_end"]["macro_f1"] == report["matched_only"]["macro_f1"] == 1
    assert report["metrics"]["claim_coverage"] == {"numerator": 35, "denominator": 35, "value": 1}
    assert report["metrics"]["joint_coverage"]["numerator"] == 2
    assert all(gate["passed"] for gate in report["gates"].values())


def test_wrong_labels_and_false_support(data):
    gold, captures, digest = data
    captures["cases"][7]["claims"][0]["label"] = "supported"
    report = score(gold, captures, digest, fabricated=True)
    assert report["end_to_end"]["confusion"]["contradicted"]["supported"] == 1
    assert report["end_to_end"]["labels"]["supported"]["false_positive"] == 1
    assert report["metrics"]["false_support"]["numerator"] == 1
    assert report["end_to_end"]["macro_f1"] < 1


def test_coverage_penalizes_omissions_failures_and_unrun_cases(data):
    gold, captures, digest = data
    captures["cases"][0].update(status="verification_failed", claims=[], mapping={}, attempts=1, latency_ms=42)
    captures["cases"][1].update(status="incomplete", claims=[], mapping={}, attempts=1, latency_ms=123.5,
                                input_tokens=200, completion_tokens=10)
    captures["cases"].pop()
    report = score(gold, captures, digest, fabricated=True)
    assert report["matched_only"]["macro_f1"] == 1
    assert report["end_to_end"]["macro_f1"] < 1
    assert report["metrics"]["omitted"]["numerator"] == 3
    assert report["metrics"]["operational_failures"]["numerator"] == 1
    assert report["metrics"]["incomplete"]["denominator"] == 26
    assert report["metrics"]["incomplete"]["numerator"] == 1
    assert report["statuses"]["not_run"] == 1
    assert report["telemetry"]["attempts"]["total"] == 2
    assert report["telemetry"]["latency_ms"]["p95"] == 123.5
    assert report["telemetry"]["input_tokens"]["observed"] == 1
    assert report["telemetry"]["completion_tokens"]["total"] == 10


def test_equivalent_claim_and_alternative_evidence(data):
    gold, captures, digest = data
    related = captures["cases"][18]["claims"][0]
    related["claim_text"] = "Pilot devices remain on hold for nine minutes."
    related["supporting_source_ids"] = ["S3"]
    report = score(gold, captures, digest, fabricated=True)
    assert report["metrics"]["source_precision"]["value"] == 1
    assert report["metrics"]["joint_coverage"]["value"] == 1


def test_partial_joint_evidence_and_invalid_references(data):
    gold, captures, digest = data
    captures["cases"][17]["claims"][0]["supporting_source_ids"] = ["S1", "S99"]
    captures["cases"][18]["claims"][0]["supporting_source_ids"] = ["S1", "S3"]
    report = score(gold, captures, digest, fabricated=True)
    assert report["metrics"]["invalid_source_ids"]["numerator"] == 1
    assert report["metrics"]["joint_coverage"]["numerator"] == 1
    assert report["metrics"]["source_precision"]["numerator"] == report["metrics"]["source_precision"]["denominator"] - 2
    assert report["gates"]["invalid_source_ids"]["passed"] is False


def test_invented_and_duplicate_claims_reported_separately(data):
    gold, captures, digest = data
    row = captures["cases"][0]
    row["claims"] += [dict(row["claims"][0], claim_id="C2", claim_text="Invented battery", label="supported"),
                      dict(row["claims"][0], claim_id="C3")]
    row["mapping"].update(C2="invented", C3="extra")
    report = score(gold, captures, digest, fabricated=True)
    assert report["metrics"]["invented"]["numerator"] == report["metrics"]["extra"]["numerator"] == 1
    assert report["metrics"]["source_precision"]["value"] < 1
    assert report["end_to_end"]["labels"]["supported"]["false_positive"] == 2


def test_empty_metric_denominators(data):
    gold, captures, digest = data
    captures["cases"] = []
    report = score(gold, captures, digest, fabricated=True)
    assert report["matched_only"]["macro_f1"] is None
    assert report["end_to_end"]["macro_f1"] == 0
    assert report["metrics"]["source_precision"]["value"] is None
    assert report["metrics"]["incomplete"]["value"] is None
    assert report["metrics"]["omitted"]["value"] == 1
    assert report["telemetry"]["latency_ms"]["median"] is None


@pytest.mark.parametrize("problem", ["offset", "source", "label", "status", "hash", "mapping", "case_id"])
def test_rejects_invalid_gold_and_saved_results(data, problem):
    gold, captures, digest = data
    claim = gold["cases"][0]["claims"][0]
    if problem == "offset":
        claim["spans"][0]["end"] += 1
    elif problem == "source":
        claim["evidence_options"][0]["support"] = ["S99"]
    elif problem == "label":
        claim["label"] = "contradicted"
    elif problem == "status":
        captures["cases"][0]["status"] = "verification_failed"
    elif problem == "hash":
        captures["gold_sha256"] = "invalid"
    elif problem == "mapping":
        captures["cases"][0]["mapping"] = {}
    else:
        captures["cases"][0]["case_id"] = "unknown"
    with pytest.raises(ValueError):
        score(gold, captures, digest, fabricated=True)


def test_live_mode_requires_frozen_gold_and_reviewed_mappings(data):
    gold, captures, digest = data
    captures["record_type"] = "live_capture"
    gold["state"] = "draft"
    with pytest.raises(ValueError, match="frozen"):
        score(gold, captures, digest)
    gold["state"] = "frozen"
    gold["cases"][0]["review_status"] = "provisional_ai"
    with pytest.raises(ValueError, match="adjudication"):
        score(gold, captures, digest)
    for row in gold["cases"]:
        row["review_status"] = "adjudicated"
    with pytest.raises(ValueError, match="mappings"):
        score(gold, captures, digest)
    for row in captures["cases"]:
        row["mapping_review_status"] = "human_reviewed"
    assert score(gold, captures, digest)["pilot_passed"] is True
    partial = deepcopy(captures)
    partial["cases"].pop()
    assert score(gold, partial, digest)["pilot_passed"] is None
    captures["record_type"] = "fabricated_test"
    with pytest.raises(ValueError, match="live_capture"):
        score(gold, captures, digest)


def test_cli_works_without_application_imports(data, tmp_path):
    _, captures, _ = data
    capture_file = tmp_path / "fabricated-capture.json"
    capture_file.write_text(json.dumps(captures), encoding="utf-8")
    result = subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "score_answer_verification.py"),
                             str(FIXTURE), str(capture_file), "--fabricated-test"],
                            cwd=tmp_path, capture_output=True, text=True, check=True)
    assert json.loads(result.stdout)["record_type"] == "fabricated_test"
