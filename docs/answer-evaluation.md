# Offline answer-quality review

Use this protocol to check how well saved answers use the evidence they received.
Start with a small set of answerable questions, partial or missing evidence,
off-topic matches, follow-ups, and two-document comparisons.

**Source provenance** means a citation card came from an eligible chunk supplied
to the model. **Claim-level support** means the passage actually supports a
statement the answer makes. The first can be tested with synthetic documents and
a mocked model. The second requires reading the answer and evidence. A genuine
card can accompany an unsupported claim or an incorrect inline page reference.
Normal Q&A shows cards from the filtered prompt evidence when a model returns
an answer. An empty or below-threshold result produces a refusal with no
cards. If every provider attempt fails, the error response and its saved
history entry carry no cards. Internal query logs still retain retrieved IDs
for debugging.
Comparisons and recommendations return no citation cards and can show a generic
introduction with empty results after a provider error.

## Frozen-evidence pilot results

The pilot tested whether generated answers stay within the evidence they
receive. Three cases covered answerable, unsupported, and partially answerable
questions. The real captures used frozen request bodies to hold the selected
passages fixed. For each saved answer, an assistant reviewer compared its
claims against the exact supplied excerpts and checked whether the answer
acknowledged missing information. The offline validator checks the saved record
and summarizes judgments. It does not assign claim grades. Prompts, excerpts,
responses, and detailed reviews remain private.

- **AQ05, answerable.** Passed with precision notes. Five claims were supported
  and two were partially supported because their wording went beyond the
  evidence. No claims were wholly unsupported or contradicted.
- **AQ09, unsupported.** Passed correctness, faithfulness, and appropriate
  refusal. The answer acknowledged that the excerpts did not establish the
  requested figure and gave no estimate.
- **AQ07, partially answerable.** Inconclusive. The journal recorded one
  outbound attempt with the approved request body. The client timed out before
  recording a response and saved no answer to grade. The journal cannot
  establish whether the provider processed the request.

The private launcher inherited HTTPX's 5-second read timeout. It now uses a
30-second read timeout and 5-second connect, write, and pool timeouts. A
simulated 8-second read returned a structured response, and a simulated
31-second read timed out with a sanitized journal. These checks preserved the
one-send limit with no retries, fallbacks, or redirects. The corrected launcher
has only been verified offline.

Retrieval quality measures whether relevant passages are found. Citation
provenance tracks whether displayed cards came from eligible passages supplied
to the model. Answer faithfulness measures whether those passages support the
claims the model actually makes. Frozen replay bypasses live retrieval and the
application's citation-card path. The two completed reviews show appropriate
handling of missing evidence in one case and overly broad wording in another.
They are too few to estimate overall reliability. Handling of partially
answerable questions remains unverified, and AQ07 is excluded from answer-quality
judgments.

## Citation-card verification

For new Q&A answers, review the exact passages included in the prompt, the
model's source selection, and the final displayed cards as separate artifacts.
The backend checks that selected IDs refer to supplied passages. Reviewers still
decide whether each cited passage supports the associated claims.

Saved cases may include an optional `attribution` object with `prompt_sources`
(local ID to canonical chunk ID), `emitted`, `accepted`, `rejected`,
`duplicates`, and `missing`. Capture the displayed cards in the existing
`citations` array and include canonical chunk IDs in `evidence`. Private debug
traces expose these attribution fields for new Q&A generations without storing
prompt text or arbitrary model strings. A null reference represents a malformed
or redacted selection. Older cases remain valid without the object. The offline
review script reports attribution counts alongside human judgments.

Measure **citation precision** as displayed cards judged to materially support at
least one answer claim divided by all displayed cards. Measure **citation
completeness** as material claims with an adequate displayed citation set divided
by all material claims that require citation. Report **invalid reference rate**
as rejected entries divided by all emitted entries, counting repeated references
separately from invalid ones. State the denominator, report missing attribution
separately, and mark zero-denominator results as undefined. Keep these measures
separate from retrieval Recall@K and MRR, which assess what was retrieved before
generation. Frozen replay alone does not exercise backend card validation or
rendering.

Q&A uses PostgreSQL eligibility checks to restrict retrieved chunks to ready
documents in the authorized collection. The service filters these chunks by
retrieval score, labels the surviving text with its source ID, filename,
and physical PDF page, and supplies it to the model. For supported answers,
the service builds public cards from the valid selected passages. Each card carries a
filename, page, excerpt, and retrieval score. Document and canonical chunk
IDs remain available internally.

Synthetic tests use a mocked provider to check prompt-to-card provenance,
exclusion of inaccessible and ineligible evidence, refusal without eligible
evidence, and provider failure. A disposable PostgreSQL and Chroma fixture
checks the canonical chunk ID and physical page number for a PDF with a blank
first page, then checks the API response and stored history. These checks
exercise the source data behind the cards. Claim support and coverage still
require a separate review of the generated answer.

The original provenance baseline passed 195 unit tests and 47 integration
tests with no failures or skips. The integration runner used disposable
PostgreSQL and Chroma and a mocked provider. The API and history were verified
end to end, and the frontend rendering path was inspected in source. See the
[engineering log](engineering-log.md#model-selected-qa-citation-attribution)
for verification of model-selected attribution.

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
