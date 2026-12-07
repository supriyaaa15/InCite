"""Validate saved answer cases and summarize human judgments offline."""

import argparse
from collections import Counter
import json
from pathlib import Path
import sys
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError


Nonblank = Annotated[str, StringConstraints(pattern=r"\S")]
PhysicalPage = Annotated[int, Field(ge=1)]
Grade = Literal["pass", "fail", "uncertain"]
SourceID = Annotated[str, StringConstraints(pattern=r"^S[0-9]{1,9}$")]


class Record(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)


class Source(Record):
    document_name: Nonblank
    page_number: PhysicalPage


class Evidence(Source):
    text: Nonblank
    chunk_id: Nonblank | None = None


class Citation(Source):
    excerpt: str
    score: float | None = None


class ModelMetadata(Record):
    name: Nonblank
    provider: Nonblank | None = None


class Judgment(Record):
    grade: Grade
    notes: Nonblank


class Review(Record):
    correctness: Judgment | None = None
    faithfulness: Judgment | None = None
    citation_support: Judgment | None = None
    citation_coverage: Judgment | None = None
    appropriate_refusal: Judgment | None = None


class Attribution(Record):
    prompt_sources: dict[SourceID, Nonblank]
    emitted: list[SourceID | None]
    accepted: list[SourceID]
    rejected: list[SourceID | None]
    duplicates: list[SourceID]
    missing: bool


class Case(Record):
    case_id: Nonblank
    question: Nonblank
    reference_answer: Nonblank
    evidence: list[Evidence]
    generated_answer: str
    citations: list[Citation]
    model: ModelMetadata | None = None
    review: Review = Field(default_factory=Review)
    attribution: Attribution | None = None


class SavedCases(Record):
    cases: Annotated[list[Case], Field(min_length=1)]


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("JSON contains a duplicate field.")
        result[key] = value
    return result


def invalid_constant(_value):
    raise ValueError("JSON contains a non-finite number.")


def validate_identities(cases):
    issues = []
    seen = set()
    for row, case in enumerate(cases, 1):
        case_id = case.case_id.strip()
        if case_id in seen:
            issues.append(f"Case {row}: duplicate case_id.")
        seen.add(case_id)
        chunk_ids = [item.chunk_id for item in case.evidence if item.chunk_id is not None]
        if len(set(chunk_ids)) != len(chunk_ids):
            issues.append(f"Case {row}: duplicate evidence chunk_id.")
        trace = case.attribution
        if trace is not None:
            if set(trace.prompt_sources.values()) != set(chunk_ids):
                issues.append(f"Case {row}: source mapping differs from identified evidence.")
            accepted_chunks = [trace.prompt_sources.get(ref) for ref in trace.accepted]
            if None in accepted_chunks or len(set(accepted_chunks)) != len(accepted_chunks):
                issues.append(f"Case {row}: accepted references must identify distinct prompt chunks.")
            if len(trace.accepted) != len(case.citations) or (trace.missing and trace.accepted):
                issues.append(f"Case {row}: attribution and displayed citations disagree.")
            if not (Counter(trace.accepted + trace.rejected + trace.duplicates) <= Counter(trace.emitted)):
                issues.append(f"Case {row}: attribution contains references absent from model output.")
    return issues


def summarize(cases):
    counts = {dimension: Counter() for dimension in Review.model_fields}
    pending_rows = []
    for row, case in enumerate(cases, 1):
        if any(getattr(case.review, dimension) is None for dimension in counts):
            pending_rows.append(row)
        for dimension, grades in counts.items():
            judgment = getattr(case.review, dimension)
            grades[judgment.grade if judgment else "pending"] += 1

    print(f"Cases: {len(cases)}. All five judgments recorded: {len(cases) - len(pending_rows)}.")
    if pending_rows:
        print("Cases with pending judgments (1-based rows): " + ", ".join(map(str, pending_rows)))
    for dimension, grades in counts.items():
        totals = ", ".join(f"{grade}={grades[grade]}" for grade in ("pass", "fail", "uncertain", "pending"))
        print(f"{dimension}: {totals}")
    traces = [case.attribution for case in cases if case.attribution is not None]
    if traces:
        print(
            f"Attribution traces: {len(traces)}. Unavailable: {sum(trace.missing for trace in traces)}. "
            f"Rejected: {sum(len(trace.rejected) for trace in traces)} / "
            f"{sum(len(trace.emitted) for trace in traces)} emitted. "
            f"Duplicates: {sum(len(trace.duplicates) for trace in traces)}."
        )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cases", type=Path, help="private JSON file of saved answer cases")
    args = parser.parse_args(argv)
    try:
        data = json.loads(
            args.cases.read_text(encoding="utf-8-sig"),
            object_pairs_hook=unique_object,
            parse_constant=invalid_constant,
        )
    except (OSError, UnicodeError):
        print("Could not read the saved cases as a UTF-8 file.", file=sys.stderr)
        return 2
    except json.JSONDecodeError as exc:
        print(f"Invalid JSON at line {exc.lineno}, column {exc.colno}.", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1

    try:
        cases = SavedCases.model_validate(data).cases
    except ValidationError as exc:
        for error in exc.errors(include_input=False, include_context=False, include_url=False):
            location = error["loc"]
            if error["type"] == "extra_forbidden":
                location = location[:-1]  # Unknown keys can themselves contain private text.
            path = ".".join(str(part + 1) if isinstance(part, int) else part for part in location)
            print(f"{path or 'input'}: {error['msg']}", file=sys.stderr)
        return 1

    issues = validate_identities(cases)
    if issues:
        print("\n".join(issues), file=sys.stderr)
        return 1
    summarize(cases)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
