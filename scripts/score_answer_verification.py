"""Score reviewed, saved verification results without loading the application."""

import argparse
from collections import Counter
from hashlib import sha256
import json
import math
from pathlib import Path
import re
from statistics import median


LABELS = ("supported", "partially_supported", "contradicted", "insufficient_evidence")
FAILURES = ("evidence_unavailable", "rate_limited", "verification_failed")
ROLES = ("support", "contradict")
GATES = {
    "claim_coverage": (">=", .90),
    "macro_f1": (">=", .80),
    "false_support": ("<=", .05),
    "source_precision": (">=", .90),
    "joint_coverage": (">=", .85),
    "invalid_source_ids": ("==", 0),
    "incomplete": ("<=", .10),
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_json(path):
    def pairs(items):
        result = dict(items)
        require(len(result) == len(items), "Duplicate JSON property")
        return result

    data = path.read_bytes()
    return json.loads(data, object_pairs_hook=pairs), sha256(data).hexdigest()


def indexed(items, key):
    require(isinstance(items, list), f"Expected list of {key} records")
    index = {}
    for item in items:
        require(isinstance(item, dict), f"Invalid {key} record")
        identity = item.get(key)
        require(isinstance(identity, str) and identity and identity not in index,
                f"Missing or duplicate {key}")
        index[identity] = item
    return index


def text_field(value):
    return isinstance(value, str) and bool(value.strip())


def refs(value):
    require(isinstance(value, list) and all(text_field(x) for x in value), "Invalid source list")
    require(len(value) == len(set(value)), "Duplicate source in one direction")
    return set(value)


def gold_options(claim, evidence):
    label = claim["label"]
    options = claim["evidence_options"]
    require(isinstance(options, list) and bool(options), "Missing evidence options")
    result = []
    for option in options:
        require(isinstance(option, dict) and set(option) == set(ROLES), "Invalid evidence option")
        support, oppose = (refs(option[role]) for role in ROLES)
        require((support | oppose) <= evidence.keys(), "Unknown gold source ID")
        valid = {
            "supported": bool(support) and not oppose,
            "partially_supported": bool(support) and not oppose,
            "contradicted": bool(oppose),
            "insufficient_evidence": not (support or oppose),
        }
        require(valid[label], "Evidence option conflicts with gold label")
        result.append({(role, sid) for role, ids in zip(ROLES, (support, oppose)) for sid in ids})
    require(type(claim["joint_required"]) is bool, "Invalid joint-evidence flag")
    require(claim["joint_required"] == all(len({sid for _, sid in option}) > 1 for option in result),
            "Joint flag must match mandatory multi-passage evidence")
    return result


def validate_gold(dataset, *, fabricated=False):
    require(dataset["version"] == 1 and text_field(dataset["dataset_id"]), "Unknown fixture schema")
    if not fabricated:
        require(dataset["state"] == "frozen", "Scoring requires frozen human-confirmed gold")
    cases = indexed(dataset["cases"], "case_id")
    require(bool(cases), "Fixture has no cases")
    for case in cases.values():
        if not fabricated:
            require(case["review_status"] in ("confirmed", "adjudicated"), "Case still awaits human adjudication")
        require(case["review_status"] in ("provisional_ai", "approved_unchanged", "corrections_approved", "confirmed", "adjudicated"), "Unknown review status")
        require(text_field(case["category"]) and isinstance(case["secondary"], list)
                and all(text_field(category) for category in case["secondary"]), "Invalid categories")
        require(case["expected_status"] == "assessed", "Contract cases belong in a separate fixture")
        evidence, answer = case["evidence"], case["answer"]
        require(isinstance(evidence, dict) and list(evidence) == [f"S{i}" for i in range(1, len(evidence) + 1)]
                and 1 <= len(evidence) <= 5 and all(text_field(p) for p in evidence.values()),
                "Invalid original evidence")
        require(text_field(answer), "Missing saved answer")
        lines = [line for line in re.finditer(r"[^\r\n]+", answer) if line[0].strip()]
        require(len(lines) <= 32, "Too many answer segments")
        segments = {f"A{i}": line.span() for i, line in enumerate(lines, 1)}
        claims = indexed(case["claims"], "claim_id")
        require(1 <= len(claims) < 6, "Ordinary cases must fit below the engine's claim cap")
        for claim in claims.values():
            require(text_field(claim["claim"]) and text_field(claim["reason"])
                    and claim["label"] in LABELS and claim["claim_id"] not in ("invented", "extra"),
                    "Invalid gold judgment")
            gold_options(claim, evidence)
            require(isinstance(claim["spans"], list) and bool(claim["spans"]), "Missing gold spans")
            previous_end = 0
            for span in claim["spans"]:
                low, high = segments.get(span["segment_id"], (-1, -1))
                start, end = span["start"], span["end"]
                require(type(start) is int and type(end) is int and max(low, previous_end) <= start < end <= high
                        and text_field(span["text"]) and answer[start:end] == span["text"], "Invalid gold span")
                previous_end = end
    return cases


def ratio(numerator, denominator):
    return {"numerator": numerator, "denominator": denominator,
            "value": numerator / denominator if denominator else None}


def classification(matrix):
    labels = {}
    for label in LABELS:
        tp = matrix[label, label]
        actual = sum(count for (gold, _), count in matrix.items() if gold == label)
        predicted = sum(count for (_, guess), count in matrix.items() if guess == label)
        labels[label] = {"true_positive": tp, "false_positive": predicted - tp, "false_negative": actual - tp,
                         "precision": ratio(tp, predicted), "recall": ratio(tp, actual),
                         "f1": ratio(2 * tp, actual + predicted)}
    scored = [entry["f1"]["value"] for entry in labels.values() if entry["recall"]["denominator"]]
    return {
        "labels": labels,
        "macro_f1": sum(scored) / len(LABELS) if len(scored) == len(LABELS) else None,
        "gold_labels_present": len(scored),
        "confusion": {gold: {guess: matrix[gold, guess] for guess in (*LABELS, "omitted")}
                      for gold in (*LABELS, "invented", "extra")},
    }


def telemetry(rows):
    result = {}
    for name in ("latency_ms", "attempts", "input_tokens", "completion_tokens"):
        values = []
        for row in rows.values():
            value = row.get(name)
            if value is None:
                continue
            require(type(value) is int and 0 <= value or name == "latency_ms" and type(value) is float
                    and math.isfinite(value) and value >= 0, f"Invalid {name}")
            values.append(value)
        ordered = sorted(values)
        result[name] = {"observed": len(values), "missing": len(rows) - len(values),
                        "total": sum(values) if values else None, "median": median(values) if values else None,
                        "p95": ordered[math.ceil(.95 * len(values)) - 1] if values else None}
    return result


def score(dataset, capture, fixture_hash, *, fabricated=False):
    cases = validate_gold(dataset, fabricated=fabricated)
    kind = "fabricated_test" if fabricated else "live_capture"
    require(capture["record_type"] == kind, f"Expected {kind} records")
    require(capture["gold_sha256"] == fixture_hash, "Gold fixture hash mismatch")
    rows = indexed(capture["cases"], "case_id")
    require(rows.keys() <= cases.keys(), "Unknown capture case")
    observed = telemetry(rows)
    matched, end_to_end, counts, statuses = Counter(), Counter(), Counter(), Counter()
    case_summary = {}
    for case_id, case in cases.items():
        result = rows.get(case_id, {"status": "not_run", "claims": [], "mapping": {}})
        status = result["status"]
        require(case_id not in rows or status in ("assessed", "incomplete", *FAILURES), "Unknown operation status")
        statuses[status] += 1
        gold = indexed(case["claims"], "claim_id")
        predictions = indexed(result["claims"], "claim_id")
        mapping = result["mapping"]
        require(status in ("assessed", "incomplete") or not predictions, "Failed result contains claims")
        require(isinstance(mapping, dict) and predictions.keys() == mapping.keys(), "Missing claim mappings")
        if predictions and not fabricated:
            require(result.get("mapping_review_status") == "human_reviewed", "Unreviewed claim mappings")
        targets = [target for target in mapping.values() if target not in ("invented", "extra")]
        require(all(isinstance(target, str) and target in gold for target in targets)
                and len(targets) == len(set(targets)), "Unknown or reused gold claim in mapping")
        local = Counter(gold_claims=len(gold), predictions=len(predictions), matched=len(targets))
        for pid, prediction in predictions.items():
            label, target = prediction["label"], mapping[pid]
            require(label in LABELS, "Invalid predicted semantic label")
            predicted_refs = {(role, sid) for role in ROLES
                              for sid in refs(prediction[f"{role}ing_source_ids"])}
            local["references"] += len(predicted_refs)
            local["invalid_source_ids"] += sum(sid not in case["evidence"] for _, sid in predicted_refs)
            if target in ("invented", "extra"):
                local[target] += 1
                end_to_end[target, label] += 1
                continue
            claim = gold[target]
            matched[claim["label"], label] += 1
            end_to_end[claim["label"], label] += 1
            options = gold_options(claim, case["evidence"])
            local["correct_refs"] += max(len(predicted_refs & option) for option in options)
            local["joint_covered"] += claim["joint_required"] and any(option <= predicted_refs for option in options)
        for gid in gold.keys() - set(targets):
            end_to_end[gold[gid]["label"], "omitted"] += 1
        local["omitted"] = len(gold) - len(targets)
        local["joint_required"] = sum(claim["joint_required"] for claim in gold.values())
        case_summary[case_id] = {"status": status, "expected_status": case["expected_status"], **local}
        counts.update(local)

    def false_support(matrix):
        return ratio(sum(matrix[label, "supported"] for label in LABELS[1:]),
                     sum(count for (gold, _), count in matrix.items() if gold in LABELS[1:]))

    covered = classification(end_to_end)
    metrics = {
        "claim_coverage": ratio(counts["matched"], counts["gold_claims"]),
        "invented": ratio(counts["invented"], counts["predictions"]),
        "extra": ratio(counts["extra"], counts["predictions"]),
        "omitted": ratio(counts["omitted"], counts["gold_claims"]),
        "false_support": false_support(end_to_end),
        "false_support_among_matched": false_support(matched),
        "source_precision": ratio(counts["correct_refs"], counts["references"]),
        "joint_coverage": ratio(counts["joint_covered"], counts["joint_required"]),
        "invalid_source_ids": ratio(counts["invalid_source_ids"], counts["references"]),
        "incomplete": ratio(statuses["incomplete"], len(rows)),
        "operational_failures": ratio(sum(statuses[status] for status in FAILURES), len(rows)),
        "cases_with_results": ratio(len(rows), len(cases)),
    }
    gate_values = {name: metric["value"] for name, metric in metrics.items()}
    gate_values.update(macro_f1=covered["macro_f1"], invalid_source_ids=counts["invalid_source_ids"])
    comparisons = {">=": float.__ge__, "<=": float.__le__, "==": float.__eq__}
    gates = {}
    for name, (op, threshold) in GATES.items():
        value = gate_values[name]
        passed = None if value is None else comparisons[op](float(value), float(threshold))
        gates[name] = {"value": value, "op": op, "threshold": threshold, "passed": passed}
    gate_results = [item["passed"] for item in gates.values()]
    pilot_passed = None if fabricated or len(rows) != len(cases) or None in gate_results else all(gate_results)
    return {"record_type": kind, "gold_sha256": fixture_hash, "metrics": metrics, "statuses": dict(statuses),
            "matched_only": classification(matched), "end_to_end": covered, "telemetry": observed,
            "case_results": case_summary, "gates": gates, "pilot_passed": pilot_passed}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path)
    parser.add_argument("capture", type=Path)
    parser.add_argument("--fabricated-test", action="store_true", help="Exercise the scorer with test data only")
    args = parser.parse_args()
    try:
        fixture, digest = read_json(args.fixture)
        capture, _ = read_json(args.capture)
        report = score(fixture, capture, digest, fabricated=args.fabricated_test)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(2, f"Invalid evaluation input: {error}\n")
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
