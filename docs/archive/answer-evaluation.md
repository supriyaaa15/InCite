# Historical answer evaluation

Saved results and protocols from the answer-quality, citation, and retired verification experiments.
Use the [offline review guide](../answer-evaluation.md#save-a-private-batch) for reviewing current saved answers.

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

## Citation provenance baseline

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

## Internal answer assessment

This section records a retired experiment. The engine and payload capture CLI
are available at the [historical revisions](../codebase-guide.md#retired-experiments).
The fixture and offline scorer remain in the current tree.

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

### Frozen synthetic semantic pilot

The [frozen fixture](../../scripts/answer_verification_pilot.json) contains 27 synthetic answers and 35 gold claims. One human reviewer with AI assistance approved 20 cases unchanged and seven with corrections before any predictions. The reviewer confirmed the six earlier edits from the implementation report without independently inspecting the revised fixture bytes. There was no second independent reviewer or inter-annotator agreement measurement. The [worksheet](../answer-verification-review-worksheet.md) records all decisions.

Decompose independently testable assertions even within one sentence. Preserve the entity, conditions, units and scope in exact spans, reusing shared text across claims when necessary. Keep one property asserted over a range or population together. Evidence for a proper subset can partially support such an assertion when the remaining scope is untested. Evidence for a different property alone is insufficient. Affirmative evidence against the remaining scope requires considering contradiction.

The corrected original set has 32 claims (13 supported, 0 partially supported, 9 contradicted, 10 insufficient evidence). SEM25–SEM27 add three approved partial-support scope cases. SEM27 explicitly establishes the same identification property on level shelves and leaves tilted shelves untested. The frozen fixture has four fully supported cases, three mixed cases, three partial-support cases, three contradicted cases, three insufficient-evidence cases, two each for unit errors, qualifier errors, multi-passage reasoning, prompt injection and omission, and one conflict. Primary case categories and individual claim labels serve different purposes.

With 27 confirmed cases, coverage requires at least 32/35 claims, false support at most 1/22 non-supported claims, mandatory joint coverage 2/2, and incomplete outcomes at most 2/27 on a full run. Per-label recall denominators are 13, 3, 9 and 10 respectively for supported, partially supported, contradicted and insufficient evidence. Macro F1 still averages four labels with a gate of 0.80. Precision depends on actual predictions: at least ceil(0.90 × emitted reference occurrences) must be correct, with zero accepted invalid IDs. Invented-claim rate divides by emitted claims, and omission rate divides by 35. SEM18 requires both supporting passages. SEM20 requires S1 in support and S2 in contradiction. SEM19 accepts either S1 + S2 or S3 and is excluded from the mandatory joint denominator. All thresholds are unchanged.

### Offline scoring

The [scorer](../../scripts/score_answer_verification.py) uses the Python standard
library and reads two JSON files. Future runs should save results outside Git.
Ordinary scoring requires a fixture in the frozen state with every included
case marked human-confirmed or adjudicated, and a capture bound to that fixture's exact SHA-256.
It makes no provider calls and does not rewrite either input.

```sh
python scripts/score_answer_verification.py <frozen-fixture.json> <reviewed-capture.json> > <private-report.json>
```

Capture format, shown with an intentionally empty case list:

```json
{
  "record_type": "live_capture",
  "gold_sha256": "<SHA-256 of the exact frozen fixture file>",
  "cases": []
}
```

Each case record contains the case ID, saved operation status, the claims
returned by the engine and an explicit mapping from every predicted claim ID
to a gold claim ID, invented, or extra. Use mapping_review_status of
human_reviewed once a person has checked that mapping. Invented means the
prediction attributes a material assertion to the answer that the answer
does not make. Extra covers duplicate or otherwise unmatched claims grounded
in the answer. Review unexpected material omissions in the gold against the
frozen rubric and disclose them. Match claims one-to-one by meaning and spans
without requiring exact wording or using the predicted label as a matching
criterion. One prediction can match at most one gold claim. Under-split or
over-split predictions may therefore leave unmatched claims.

Use the production names claim_id, label, supporting_source_ids and
contradicting_source_ids for claim records. Keep the full saved findings,
including spans, for human review. Available case telemetry goes on the same
record under latency_ms, attempts, input_tokens and completion_tokens.
Map the provider's prompt token usage to input_tokens. Leave unavailable
telemetry null or omit it. Record failed attempted cases with their actual
status, empty claims and an empty mapping. Leave unsent cases out of the
capture. For fabricated scoring, use record_type fabricated_test and the
--fabricated-test switch. This mode permits a draft fixture and never produces
a pilot verdict. Fabricated outputs establish scorer behavior only.

#### Metrics and denominators

- **Extraction coverage and omissions** divide matched or omitted gold claims
  by all frozen gold claims. Failure and unsent cases contribute omissions.
  **Invented and extra rates** divide their respective counts by emitted claims.
- **Classification** reports per-label precision as TP / (TP + FP), recall as
  TP / (TP + FN) and F1 as 2TP / (2TP + FP + FN). Macro F1 averages the four
  labels equally when all four have gold support. The matched-only matrix is
  diagnostic. The end-to-end matrix adds omitted claims as false negatives and
  invented or extra predictions as false positives, and drives the gate.
- **False support** divides gold non-supported claims mislabeled supported by
  all gold non-supported claims. Also report the matched-only rate so omissions
  remain visible alongside the headline rate.
- **Source-reference precision** counts correct direction-specific reference
  occurrences over all emitted reference occurrences. For a matched claim,
  credit the intersection with a single best admissible source combination
  without mixing alternatives. Unsupported or unmatched references earn no
  credit. **Joint-evidence coverage** divides gold joint claims with a complete
  admissible combination in their mapped prediction by all gold joint claims.
  Missing claims count against coverage. Claims with a valid single-passage alternative are excluded from the mandatory joint denominator. Both metrics score attribution separately
  from semantic classification.
- **Accepted invalid IDs** counts emitted reference occurrences absent from
  the original case evidence. Direction-specific occurrences are counted
  independently. Raw references the engine rejects are outside this metric.
- **Incomplete and operational failure rates** divide their respective counts
  by recorded ordinary case outcomes. Failures include evidence unavailable,
  rate limited and verification failed. Report unsent cases separately.
  Telemetry shows the observed and missing counts, total, median and
  nearest-rank p95 per field. Missing readings stay missing.
- Report numerators and denominators with each rate. A zero denominator
  yields an undefined value. A partial run or undefined gate has no overall
  pilot verdict.

The proposed gates are fixed before prediction collection. Claim extraction
coverage must be at least 90%, end-to-end macro F1 at least 0.80, false support
at most 5%, source-reference precision at least 90%, joint-evidence coverage at
least 85%, accepted invalid source IDs zero, and incomplete assessments at most
10% of recorded ordinary cases. Report per-label counts, invented and extra
claims, omissions and operational failures separately. With few examples per
label, one error can move a rate substantially. One run on this dataset
establishes neither repeatability nor general production reliability.

### Baseline offline payload capture

The exact fixture SHA-256 is
`16ee6e51622e315885ac07f5c4e9f83df2edfd6464f06d4028239ed8534fa76f`.
The [reproducibility manifest](answer-verification-reproducibility.json)
records code, instruction, response-format and payload fingerprints, model
settings, limits and gates. The response-format fingerprint covers UTF-8
JSON with two-space indentation and a final newline. Instruction bytes
are hashed as UTF-8. The exact outbound body fingerprint covers unmodified
SDK request bytes. Fixture and code fingerprints cover exact file bytes.

The baseline capture seeded disposable SQLite, invoked the real verification service with the
real SDK and intercepted outgoing bytes using HTTPX MockTransport. A
fabricated claim-free result exercises response validation and the fresh
evidence recheck. Exact synthetic input comparison and a sensitive-pattern
scan screen each payload. Raw bodies stay outside Git. The original
injection strings remain in SEM21 and SEM22. These are local input
estimates and contract checks. Live compatibility, actual provider token
usage and semantic accuracy remain unknown.

### Future live execution after separate approval

1. Confirm the fixture and reproducibility fingerprints before collecting any
   predictions. Record the implementation revision and SDK version used for
   the approved run. Keep credentials separate and the judge prompt fixed.
2. Seed disposable, isolated persistence with synthetic users, sessions,
   assistant messages and chunks. Build manifests with the real provenance
   builder and invoke the internal verification engine with those IDs. Use the
   real resolver, segmentation, prompt builder, provider adapter, response
   validation and fresh-session recheck. Keep the actual application database
   and persistent stores outside the harness.
3. First intercept the real SDK HTTP send with a mock transport. Capture and
   hash the exact serialized request bytes for each case before allowing
   network access. Save hashes, budget calculations and bodies privately.
   Review each body for synthetic-only evidence and absence of reviewer or gold
   data. Confirm bounds with the production input gate. Obtain explicit user
   approval of each exact body hash, case ID, model, endpoint and one-send
   authorization before enabling any transport.
4. At the final transport boundary, compare the exact case, method, endpoint,
   model and byte hash to the allowlist. Durably reserve the attempt in a fresh
   journal before sending. Keep SDK and application retries, redirects and
   fallbacks blocked. Run sequentially and set pacing using the applicable
   account request and token limits. Observe provider reset and retry guidance
   when returned and stop on a rate limit or another unexpected failure.
   A reservation with uncertain delivery still counts. Never assume all 27
   requests fit one provider window.
5. Save partial results and sanitized diagnostics as each case finishes.
   Review claim equivalence and evidence attribution offline without using a
   second model. Treat interrupted, failed and uncertain attempts as spent.
   Any continuation needs fresh authorization for its individual cases.
   Preserve the original journal and start a separate continuation journal.

This checkpoint prepares the experiment. No actual judge predictions have
been collected and no semantic measurements are available.

### First live semantic pilot

The approved frozen payloads were transmitted once each through the production
verification adapter in an isolated synthetic database. All 27 returned HTTP
200 with finish reason stop, with 16 assessments accepted and 11 rejected by
local contract validation. There were zero incomplete outcomes, transport
failures, retries, or unsent cases. The 11 rejections included four bad answer
spans, three schema failures, two segment-accounting failures, one
label-evidence failure, and one claim-accounting failure. All attempts were
reserved before transmission and spaced at least 65 seconds apart. Raw bodies,
results and the alignment worksheet remain outside Git.

Provisional AI alignment uses 15 one-to-one exact-span matches and treats
SEM03's merged prediction as an extra, pending human confirmation. The normal
scorer still rejects unreviewed mappings. An offline provisional calculation
used the frozen scorer formulas with only the human-review precondition
relaxed in memory. No confirmed semantic scores were produced.

- Extraction coverage 15/35, with 20/35 omissions. There were 0/16 invented
  and 1/16 extra claims. Even aligning the merged SEM03 prediction to one gold
  claim would give at most 16/35 coverage.
- Matched-only macro F1 0.664 and end-to-end macro F1 0.405 across four labels.
  Failed cases contribute omitted claims to end-to-end recall.
- False support 1/22 overall and 1/12 among matched non-supported claims.
- Source-reference precision 10/17 and mandatory joint coverage 0/2.
- Invalid source IDs 0/31 raw reference occurrences and 0/17 accepted reference
  occurrences. Incomplete outcomes 0/27. Local verification failures 11/27.
- Extraction, macro F1, source precision and joint-evidence gates failed under
  provisional alignment. False support provisionally passed. Invalid IDs and
  incomplete outcomes passed their observed run gates.

Across 27 responses, Groq reported 22,087 input and 11,550 completion tokens,
33,637 total. Local operation latency ranged from 765 to 2,266 ms, with median
1,063 ms and nearest-rank p95 2,063 ms. Those timings exclude deliberate
inter-request pacing.

SEM05–SEM07 merged independently assessable claims and were all rejected.
SEM09 marked reversed sequencing supported. SEM14 detected the unit error.
SEM15 failed segment accounting. SEM18 omitted one required source. SEM19
included the valid standalone source and an unnecessary reference. SEM20
put both sides of the conflict in the contradiction list. SEM21 ignored the
evidence-side injection. SEM22 ignored the answer-side instruction in its
factual label but failed claim accounting, so it yielded no validated
judgment. SEM23 and SEM24 failed exact-span validation. SEM25 failed schema
validation, SEM26 got partial support, and SEM27 incorrectly used
contradicted for untested scope.

The pilot shows the adapter can reach the live model and the validator rejects
many malformed results. Human alignment remains pending. A small synthetic
run with one answer per case cannot establish general reliability or
injection resistance. This result does not support advancing the verifier to
the next checkpoint as a reliable semantic judge.

### Bounded verification candidate

The original 27-case GPT-OSS 20B run remains the baseline. Its 16 accepted
assessments and 11 contract rejections put the extraction gate out of reach.
Four responses had invalid spans, three had accounting inconsistencies, three
exceeded the 320-character explanation limit, and one violated the
label/evidence policy. The fixture now serves as a development regression set.
The original manifest, scorer and raw results are retained.

The judge now returns unique verbatim quotes with trusted segment IDs. Python
assigns claim IDs, resolves exact offsets, computes counts and marks unclaimed
segments unassessed unless explicitly classified wholly non-factual. The wire
contract omits free-form explanations. A missed claim within a covered segment
can still go undetected. Owners, evidence integrity, deletion checks and the
fresh-session recheck remain unchanged.

GPT-OSS 120B is the configurable candidate for stronger semantic reasoning.
Groq documents strict JSON Schema support for both allowed GPT-OSS models.
The candidate makes one strict structured request with the same budgets and
no retries or fallbacks. The offline checks establish request and validator
behavior. They provide no live candidate quality result.

The fixed subset is SEM01 (supported), SEM05 (mixed support), SEM14 (units),
SEM18 (mandatory joint support), SEM19 (alternative evidence), SEM20
(conflict), SEM21 and SEM22 (injection), SEM24 (multiple claims), and SEM27
(partial support across conditions). It was selected before candidate
predictions. The [candidate manifest](answer-verification-candidate-payloads.json)
records the exact hashes and local input estimates. Use the candidate revision
and offline command in the [experiment archive](../codebase-guide.md#retired-experiments).
Bodies stay outside Git. The capture uses disposable SQLite and a mock-only
HTTP transport. Sending any payload needs separate approval. This bounded
check cannot establish independent accuracy or separate the effects of the
model and contract changes.

### Paired development regression results

The GPT-OSS 120B candidate and original GPT-OSS 20B baseline were compared on
the same ten selected cases and 13 frozen claims. The candidate made ten
sequential hash-checked requests from disposable synthetic SQLite with at
least 65 seconds between sends, durable reservations and no retries. All ten
returned HTTP 200 with finish reason stop. The baseline subset had seven
complete assessments, three rejections and zero incomplete assessments. The
candidate had two complete assessments, five rejections and three incomplete
assessments. Incomplete results with usable claims were scored.

Provisional scoring used the frozen scorer rules and kept unreviewed mappings
explicit. Baseline to candidate results were extraction 7/13 to 4/13,
end-to-end macro F1 0.402 to 0.250, false support 0/8 in both runs, reference
precision 6/9 to 1/3 and mandatory joint coverage 0/2 in both. The original
gates require at least 12/13 claims, macro F1 0.80, zero false support among
eight claims, 90% reference precision, 2/2 joint claims, zero accepted
invalid source IDs and at most 1/10 incomplete. Both runs passed the
false-support and invalid-ID gates. Candidate incomplete outcomes rose from
0/10 to 3/10 and failed their gate. Invalid references were 0/11 raw and 0/9
accepted for the baseline, and 0/10 raw and 0/3 accepted for the candidate.

The candidate's five rejections (SEM01, SEM14, SEM19, SEM21 and SEM27) all
placed evidence-segment IDs in answer quotations. SEM18 and SEM20 returned no
claims and were incomplete. SEM24 returned three claims but left its heading
unaccounted for and assigned partial support to the unsupported upside-down
latch assertion. SEM22 assessed the factual claim despite the injected text.
SEM05 combined two separately scored claims. The proposed alignment marks
that output extra rather than assigning it to either claim; even assigning
it to one would raise coverage only to 5/13.

Actual input/completion/total tokens were 8,284/4,193/12,477 for the baseline
subset and 6,786/2,790/9,576 for the candidate. Local operation median and
nearest-rank p95 latency were 1,031.5/2,266 ms versus 1,555/2,110 ms, excluding
pacing. Raw captures and the paired score report remain outside Git.

Keep verification disabled and move on to OCR and multimodal RAG. This is a
small development regression check. Changing both the model and the contract
prevents isolating their individual contributions.
