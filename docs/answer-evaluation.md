# Offline answer-quality review

Use this protocol to check how well saved answers use the evidence they received.
Start with a small set of answerable questions, partial or missing evidence,
off-topic matches, follow-ups, and two-document comparisons.

**Source provenance** means a citation card came from an eligible chunk supplied
to the model. **Claim-level support** means the passage actually supports a
statement the answer makes. The first can be tested with synthetic documents and
a mocked model. The second requires reading the answer and evidence. A genuine
card can accompany an unsupported claim or an incorrect inline page reference.
Normal Q&A can still show retrieved cards with an explicit provider error.
Comparisons and recommendations return no citation cards and can show a generic
introduction with empty results after a provider error.

## Save a private batch

Keep questions, captured evidence, answers, judgments, and raw results in
`../evaluation/local/` outside the repository. Assign each case a unique ID.
Write the reference answer from the approved source before looking at the saved
answer. For an unsupported question, describe what the answer should acknowledge
or decline. Use a synthetic case if no approved capture exists.

Record each evidence block in the order sent to the model, with the exact text
it saw, filename, and one-based physical PDF page. Keep the chunk ID if known.
For a comparison or recommendation, use the excerpts supplied to the model,
including any truncation. Save the returned answer and citation cards as they
were, including any incorrect references. Include section or recommendation text
in `generated_answer` when reviewing those response types. Use an empty array
when no evidence was supplied or no cards were returned. Use an empty answer
string only when the captured answer was empty. Include the model name and
provider only when known for the actual response. A configured default may
differ from the model that answered.

This synthetic example shows the format. Each judgment can be omitted or
set to `null` while pending.

```json
{
  "cases": [
    {
      "case_id": "synthetic-1",
      "question": "What color is the marker?",
      "reference_answer": "The marker is blue.",
      "evidence": [
        {"document_name": "fixture.pdf", "page_number": 2, "text": "The marker is blue."}
      ],
      "generated_answer": "The marker is blue.",
      "citations": [
        {"document_name": "fixture.pdf", "page_number": 2, "excerpt": "The marker is blue.", "score": 0.9}
      ],
      "model": {"name": "synthetic-model", "provider": "test"},
      "review": {
        "correctness": {"grade": "pass", "notes": "The reported color matches the reference."}
      }
    }
  ]
}
```

## Review and summarize

For each dimension, enter `pass`, `fail`, or `uncertain` with a short note
explaining the call. Review the full supplied passage when a card excerpt is
too short to decide.

- **correctness** — Does the answer give the requested facts or comparison accurately and completely?
- **faithfulness** — Do the supplied passages support every material factual claim?
- **citation_support** — Does each card or inline reference support the claim it appears to back?
- **citation_coverage** — Can the reviewer trace every material claim that needs evidence to a supporting citation?
- **appropriate_refusal** — Does the answer respond when evidence is sufficient and acknowledge gaps or decline when it is insufficient?

Record `uncertain` with a reason when a dimension cannot be judged, such as
citation coverage for a refusal that makes no factual claims. Missing
judgments remain pending. A correct statement can still fail faithfulness
if it relies on facts outside the supplied evidence.

From the repository in PowerShell, run:

```powershell
.\.venv\Scripts\python.exe -B scripts/review_answers.py ../evaluation/local/answer-cases.json
```

The tool prints batch counts, pending row numbers, and per-dimension totals.
It reads the case file without rewriting it or contacting the app, stores,
or Groq. Exit code `0` means the structure is valid, `1` signals invalid
records, and `2` signals an unreadable file or incorrect invocation. A case can
contain a wrong citation or a failed answer and still be structurally valid.

Report the number of cases, how they were selected, captured model details,
reviewer provenance, and the pass, fail, uncertain, and pending counts by
dimension. Call synthetic verification a test of code behavior. Report
quality measured on reviewed saved answers only, with the case count and
limitations. Any live capture should be separately authorized and use a fixed
case and request budget, including retries. Reuse the saved output for review.
