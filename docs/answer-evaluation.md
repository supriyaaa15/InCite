# Offline answer-quality review

Use this protocol to check how well saved answers use the evidence they received.
Start with a small set of answerable questions, partial or missing evidence,
off-topic matches, follow-ups, and two-document comparisons.

**Source provenance** means a citation card came from an eligible chunk supplied
to the model. **Claim-level support** means the passage actually supports a
statement the answer makes. The first can be tested with synthetic documents and
a mocked model. The second requires reading the answer and evidence. A genuine
card can accompany an unsupported claim or an incorrect inline page reference.
For supported Q&A replies, cards use the model's validated selections from
filtered prompt evidence. An empty or below-threshold result produces a refusal with no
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

Source navigation is a separate check. Verify that a new citation's document
UUID opens the authorized original PDF at its one-based physical page, including
when blank or scanned pages precede the citation. Use duplicate display names to
test that the link follows the UUID. Legacy and deleted-document citations can
retain useful excerpts even when the original page cannot be opened. A correct
page jump establishes file and page identity. Claim-level support still requires
reviewing the answer against the evidence.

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

## Paired citation-quality pilot

Eleven frozen questions covered focused, multi-passage, partially answerable,
and unsupported requests from one Bitcoin book. Each pair used the same
saved answer, hybrid Top-K 5 prompt evidence, model configuration, support
gate, and excerpt formatter. One display exposed every eligible prompt
passage when the gate was open. The other exposed the validated selections
from that same response. Each pair required one generation.

Three original requests succeeded and eight returned HTTP 429 under the
provider's 8,000-token-per-minute limit. A separately approved continuation
sent each rate-limited case once with at least 65 seconds between attempts.
All eight succeeded with the original request bytes. Separate journals
preserve both runs. The source-sharing screen missed published sample
recovery codes in one payload. That screening gap remains relevant to any
future approval of excerpts containing examples.

All judgments were **AI-assisted and provisional**. Zero cases were
human-reviewed. All-passage versus model-selected results were:

- Full-chunk precision 23/40 (57.5%) versus 16/16 (100%).
- Displayed-excerpt precision 16/40 (40%) versus 11/16 (68.8%).
- Full-chunk completeness 33/41 (80.5%) versus 30/41 (73.2%).
- Displayed-excerpt completeness 10/41 (24.4%) versus 7/41 (17.1%).
- Essential coverage 6/6 with full chunks and 2/6 with displayed excerpts
  under both policies. Unsupported-answer leakage was 0/2 under both.

Model selection removed 24 of 40 cards. There were no invalid references
among 18 emitted and no missing attributions among the eight eligible
replies. Six of 36 prompt-supported claims lacked adequate selected
full-chunk support. Three losses came from the selected subset and three
from a partially answerable response whose model support flag closed the
gate for both displays.

The pilot did not meet its provisional rule. Excerpt precision rose and
there was no additional loss of essential coverage, but mean per-case
excerpt completeness fell 5.93 percentage points against a five-point
tolerance. A zero-card refusal contributes no precision or completeness
denominator. A zero-card reply that makes material claims contributes
zero completeness. The one-book, one-model sample is too small for
general conclusions. Valid references establish prompt membership, and
some answers still contain overbroad or incorrect claims. Raw material
and review files remain private.

### Fixed-source excerpt comparison

The current selector ranks single sentences by distinct question-word
overlap, keeps the first tie, and truncates after ranking. It can select
a sentence that names the topic while omitting the detail used to answer.
It can also reward matching words beyond the text ultimately shown.

An offline variant ranked one sentence or two adjacent sentences by
question-word overlap plus twice the answer-word overlap. It scored the
visible candidate text, kept a 220-character limit, and preserved source
wording with whitespace normalization and an ellipsis when clipped. No
answer, evidence, support gate, source ID, or page metadata changed.
The production baseline reproduced all 16 saved cards exactly.

With AI-assisted judgments and zero human reviews, excerpt precision
rose from 11/16 to 14/16 and claim completeness from 7/41 to 8/41.
Essential multi-passage excerpt coverage fell from 2/6 to 1/6. One
candidate replaced a direct example about a Bitcoin change output with a
cash analogy that no longer established the essential claim. The same
answer gained support for a different claim, so its completeness count
alone hid the regression. The current selector remains in use.

Mean excerpt length moved from 173.3 to 184.3 characters. In a warmed
local benchmark of eight card-bearing replies with 160 runs per arm and
reply, median time to format the cards moved from 1.23 to 2.09 ms
(p95 from 2.36 to 3.75 ms). These are local selector measurements.
The comparison reused the same pilot cases and evidence for an exploratory
AI review. It cannot establish general quality or factual accuracy.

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

## Evidence provenance for saved answers

Retrieval diagnostics list ranked candidates before prompt filtering. Citation
cards expose selected excerpts. For new supported structured Q&A, the private
message manifest records the exact ordered passage identities and fingerprints
used by generation. SHA-256 checks text integrity, including whitespace and
Unicode, while ownership and stage-specific eligibility are checked separately.
The fingerprint establishes byte equality under the hash assumption. Entailment
and document accuracy require separate assessment. Claim-level verification
remains unimplemented.

The internal resolver reads the original chunks from PostgreSQL. Missing or
changed chunks, malformed manifests, and inactive documents or collections
make the complete original evidence unavailable. Historic messages have no
manifest. Evidence resolution uses no citation excerpts and performs no new
retrieval.


## Internal answer assessment

An LLM-as-a-Judge reads a saved answer and its complete original prompt evidence.
The engine accounts for each nonblank line, then asks the model to identify
atomic factual claims using exact answer spans. The spans preserve numbers,
units, negations and qualifiers. One line can contain several claims, and one
claim can require several passages. Exact offsets and valid source identifiers
establish traceability. Coverage and semantic accuracy require separate review.

- **Supported** means the evidence establishes every material part.
- **Partially supported** means the evidence establishes some material parts.
- **Contradicted** requires affirmative conflicting evidence. When the record
  both supports and contradicts a material part, record both sets and explain
  the conflict under this label.
- **Insufficient evidence** means the evidence neither establishes nor
  sufficiently contradicts the claim. This label carries no supporting or
  contradicting source IDs.

Operation statuses are separate from claim labels. Unassessed segments,
truncated output, unsupported answer formats, oversized inputs and reaching the
six-claim cap produce incomplete assessments. Evidence unavailability, rate
limiting and failed verification have separate outcomes. Authorization and
storage failures keep their existing error distinctions. A structurally valid
assessment can still omit a material claim or assign an incorrect label. Prompt
instructions and local validation reduce some injection risks. Embedded text can
still influence the judge. The assessor runs without tools and saves no results.
Using a separate judge from the same model family leaves room for correlated
errors. Independent human labels are needed to measure agreement and accuracy.

The documented GPT-OSS 20B API supports JSON Schema output. This implementation
uses best-effort schema output followed by strict local validation, one request
at most, no fallback and at most 2,048 completion tokens. The 8,000-token input
gate counts serialized UTF-8 bytes for the prompt, instructions, segment
metadata, complete evidence and schema, then reserves 1,024 tokens for framing.
This conservative bound uses GPT-OSS's byte-BPE tokenizer design and can be
more restrictive than actual tokenization. Provider-side framing is unmeasured.
Reported usage above either limit invalidates the result if usage is available.
No live requests have tested model compatibility, token usage or latency.
[Groq Structured Outputs](https://console.groq.com/docs/structured-outputs),
[Groq GPT-OSS 20B](https://console.groq.com/docs/model/openai/gpt-oss-20b),
[GPT-OSS tokenizer](https://github.com/openai/gpt-oss/blob/main/gpt_oss/tokenizer.py)

### Proposed human-reviewed semantic pilot

Freeze about 24 synthetic saved answers with exact original evidence and source
labels. Start with roughly six cases anchored in each of the four labels and
use mixed-label answers so results can be reported by claim as well as by case.
Include unit and numerical errors, negation, joint multi-passage evidence,
irrelevant cited excerpts, affirmative conflicts, injection in both answers
and passages, several claims in one segment, and plausible details absent from
the answer. Include separate challenge cases for expected incomplete outcomes.

Two people should independently label atomic material claims with exact spans,
semantic labels, and admissible supporting and contradicting passage sets.
Record disagreements and adjudicate before freezing the fixture and rubrics.
Preserve unresolved items and report their count outside scored denominators.
Match judge claims to gold claims one-to-one using the frozen span and semantic
rubric. Unmatched gold claims count as misses. Unmatched judge claims count as
extra claims and are reviewed for invention. Score all within-budget eligible
cases and report incomplete outcomes separately. Freeze the prompt, payloads
and scoring rules before making any authorized test calls.

Proposed pilot gates:

- At least 90% of gold material claims extracted, with zero invented claims on
  injection cases.
- Macro F1 of at least 0.80 and precision and recall of at least 0.75 for each
  label. Report raw counts and every label's support. Missing gold claims count
  against recall.
- At most 5% of adjudicated non-supported gold claims wrongly marked supported.
  Report missed claims separately.
- At least 90% precision across cited support and contradiction references and
  at least 85% coverage of required joint evidence sets, with zero accepted
  source IDs outside the manifest.
- At most 10% incomplete outcomes on ordinary within-budget eligible answers.
  All explicit boundary fixtures should give the expected incomplete outcome.

Report counts, latency and token usage by outcome, including provider failures.
These are proposed gates for a small pilot. New holdout cases would be needed
after tuning. This checkpoint has no semantic measurements.
