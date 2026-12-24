# Retrieval evaluation pilot

The [offline answer-quality protocol](answer-evaluation.md) uses saved
answers and their exact evidence to review a separate part of the pipeline.

The 30 human-authored questions are a local pilot for testing the evaluation process. The checked-in `scripts/questions.json` is a template in a clean checkout. Use an approved local copy of the labeled dataset. Keep corpus identifiers, questions, excerpts, and review records outside published results unless cleared for sharing.

## Validate the dataset

From the repository root in PowerShell, choose a new report filename for each run.

```powershell
.\.venv\Scripts\python.exe -B scripts/validate_retrieval_pilot.py --questions scripts/questions.json --report "$env:TEMP\incite-pilot-structure.md"
```

The pilot requires a unique `_id`, question text, a collection UUID, expected document filenames, and at least one exact `expected_chunks` value. Each chunk ID has the form `{document_uuid}_p{page_number}_c{chunk_index}`. Pages start at one and chunk indices start at zero. Filenames are review hints. Verify document UUIDs, because filenames can repeat. The retrieval benchmark accepts the same core fields and allows expected document filenames to be omitted. This pilot requires them for review.

The validator opens no stores. It reports structural issues by row number, label counts, and document coverage counts. It returns 0 for structurally valid inputs, 1 for validation findings, and 2 for input or output errors. Reports use exclusive creation, so an existing report or input cannot be overwritten.

## Review relevance

Read each question by ID in the dataset. Open the candidate evidence using a stable local reference. Save judgments in a separate JSON file. The question ID joins each judgment to the original question text. Corpus and index IDs identify one frozen manifest and one index build.

```json
{
  "corpus_id": "synthetic-corpus-v1",
  "index_id": "synthetic-index-build-1",
  "judgments": [
    {
      "question_id": "fixture-question-1",
      "document": "fixture.pdf",
      "chunk_id": "00000000-0000-0000-0000-000000000001_p1_c0",
      "evidence_ref": "fixture.pdf, page 1, chunk 0",
      "judgment": "uncertain",
      "manually_verified": false,
      "notes": "Check whether the rest of the page answers the question."
    }
  ]
}
```

Use `relevant` for direct support, `partially relevant` for incomplete support, `irrelevant` for no useful support, and `uncertain` when evidence is unavailable or ambiguous. Mark a resolved judgment verified after reading the evidence. Add an extra row for each alternative valid chunk. A verified original label can be judged irrelevant. A structural pass and review coverage count provide no relevance guarantee.

```powershell
.\.venv\Scripts\python.exe -B scripts/validate_retrieval_pilot.py --questions scripts/questions.json --review "$env:TEMP\incite-pilot-review.json" --report "$env:TEMP\incite-pilot-review-report.md"
```

Pool candidates from several retrieval modes, hide their originating mode and rank, and let reviewers add evidence outside that pool. Resolve uncertain judgments before scoring. Synthetic questions often echo their source chunk. The originating chunk and the BM25 proposal list are starting points for review.

## Verify corpus and index before scoring

Prepare a frozen, approved disposable corpus and record document content hashes, ownership and collection mapping, chunk settings, embedding and reranker revisions, and the index build identity. Keep stable evaluation references with an explicit mapping to store UUIDs. Re-ingestion may assign different IDs or change chunk boundaries.

### Verify approved exports

Use exports from the same frozen, authorized build. The verifier accepts local JSON only and has no database or Chroma connection options. Export only from an approved disposable corpus. Existing application stores require separate authorization.

Each JSON object has `corpus_id`, `index_id`, and `collection_id`. Use the same values in all three files. The manifest also specifies the expected `owner_id` independently of the exports.

- **SQL export.** Set `status` to `ok` only after verifying the collection exists and the read succeeds. Include the collection's actual `owner_id`, boolean `collection_pending`, and a `rows` array. In a read-only PostgreSQL transaction, join chunks to documents and collections for all original and additional label IDs. Preserve duplicate rows and rows with wrong ownership or deletion state for diagnosis. Each row contains `id` (the stored `chroma_id`), `document_id`, `collection_id`, `owner_id`, `page_number`, `chunk_index`, `filename`, `document_status`, boolean `document_pending`, and `text_sha256`.
- **Chroma export.** Use existing-collection lookup on a disposable copy, then `get(ids=..., include=["documents", "metadatas", "embeddings"])`. Set `status` to `ok` only if the intended collection exists and the read succeeds. Each entry in `rows` contains the returned `id`, metadata `document_id`, `page_number`, `chunk_index`, boolean `vector_present` derived from the returned embedding, and `text_sha256`. A missing ID stays absent. Record failed or unavailable reads with a non-`ok` status.
- Compute each hash over the exact stored text's UTF-8 bytes. Keep the manifest and exports local. The verifier trusts their provenance and does not authenticate or generate them. The disposable integration test shows how to extract and hash the fields using real stores.

```powershell
.\.venv\Scripts\python.exe -B scripts/verify_retrieval_corpus.py --questions scripts/questions.json `
  --manifest "$env:TEMP\pilot-manifest.json" --sql-export "$env:TEMP\pilot-sql.json" `
  --chroma-export "$env:TEMP\pilot-chroma.json" --report "$env:TEMP\pilot-corpus-report.md"
```

Add `--review PATH` to include alternative evidence from the review file. Choose a new report filename on each run. Exit 0 means the checked labels matched the exports. Exit 1 means the report lists unresolved labels by question row and label position. Positions start at one, with original labels first and then additional judgments in review order. Exit 2 means an input, output, store-export, or corpus identity error prevented verification. Reports omit source text and store identifiers. Resolve every finding and complete human review before scoring.

Run the synthetic verification through the PostgreSQL 16 Docker runner. It provisions its own database and Chroma storage.

```powershell
.\.venv\Scripts\python.exe -B scripts/run_phase1a_integration.py
```

The original three pilot PDFs and matching index manifest were not found in the approved repository files. A clean synthetic verification exercises the workflow. It cannot establish relevance, original source identity, or index alignment for the 30 local pilot questions.

## Benchmark protocol

Freeze source questions and answers before retrieval. Separate tuning questions from held-out questions. A holdout from the same PDFs tests new questions on a familiar corpus. Hold out documents to test generalization. Report human-authored and synthetic results separately, and state whether judgments were AI-assisted or independently human-reviewed.

Use identical questions, index versions, eligibility checks, and retrieval depth. Export only fully relevant chunks in the binary expected labels. Keep partial grades separately for graded analysis. Review previously unjudged results before scoring. Pooled labels can omit valid evidence outside the pool.

- **Recall@K** averages each question's fraction of relevant labels found at ranks 1, 3, and 5.
- **Precision@5** divides relevant hits by five, including unfilled slots.
- **MRR@5** averages the reciprocal rank of the first relevant hit in the top five. A miss contributes zero.

Use the [benchmark CLI](#benchmark-cli) with approved labeled inputs. Use a separate single-mode run for vector and hybrid. The comparison flag runs vector and hybrid. For the historical three-mode benchmark, use the [archived revision](codebase-guide.md#retired-experiments). The runner requires a depth of at least five and rejects logged retrieval failures and unexpected fallbacks. A valid empty result is a miss. The two-mode held-out pilot used a separate discovery run, then scored the saved rankings after checking every returned label.

Record cold and warm latency separately on the same hardware. Warm each mode and rotate the mode order for paired timing. Record query count alongside nearest-rank p50 and p95. Keep returned IDs and per-question results outside Git. See [ADR 007](decisions/007-hybrid-retrieval-default.md) for the provisional findings.

## Hybrid versus vector on held-out questions

The same three PDFs were used for the pilot and the 12 questions held out
at the question level. Hybrid found at least one relevant top-five result
for 12 of 12 questions, compared with 9 of 12 for vector search alone.
Those are question-level hit counts. Recall@5, which measures the fraction
of labeled relevant chunks retrieved per question, was 91.7% for hybrid
and 70.8% for vector.

Relevance judgments were AI-assisted and provisional, with zero
human-reviewed questions. The comparison covers retrieval over a familiar
corpus. Document-level generalization and generated-answer accuracy
remain unverified. See the [hybrid retrieval decision](decisions/007-hybrid-retrieval-default.md)
for the comparison protocol and latency caveats.

## Retrieval depth sensitivity

The offline sweep compared K=3, 5, 10, and 15 across 18 pilot and 12
held-out questions. Eight timed repetitions per question and depth yielded
960 timed retrievals after 120 warm-ups. Depth order rotated between
repetitions. The run used the production hybrid path, cached MiniLM weights,
a disposable copy of the archived Chroma index, and read-only PostgreSQL
eligibility checks. Chunking, RRF, thresholds, and labels were held fixed.
All runs stayed in hybrid mode, and rankings were stable within the process.
Each depth has 144 pilot and 96 held-out latency samples.

Recall, MRR, and hit rate credit known fully relevant passages. Binary
precision divides known fully relevant hits by the requested depth, so it
is a lower bound conditional on the existing labels. Graded nDCG uses the
fixed judged pool for its ideal ranking and gains of 3, 1, and 0 for fully
relevant, partially relevant, and irrelevant results. Unjudged passages keep
their ranks and receive no observed gain. All 228 judgment references
matched the archived index. **All relevance judgments remain AI-assisted
and provisional, with zero human-reviewed questions.**

### Pilot results

| K | Recall@K | Precision@K | MRR@K | nDCG@K | Hit rate | p50 / p95 ms | Mean returned / kept | Mean context tokens |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 | 75.7% | 51.9% | .852 | .842 | 88.9% | 266 / 1,279 | 3 / 3 | 1,845 |
| 5 | 89.8% | 36.7% | .874 | .847 | 100% | 272 / 1,105 | 5 / 5 | 3,040 |
| 10 | 95.9% | 20.6% | .828 | .857 | 100% | 262 / 1,206 | 10 / 10 | 5,875 |
| 15 | 97.8% | 14.1% | .828 | .868 | 100% | 280 / 1,445 | 15 / 15 | 8,663 |

### Held-out results

| K | Recall@K | Precision@K | MRR@K | nDCG@K | Hit rate | p50 / p95 ms | Mean returned / kept | Mean context tokens |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 | 83.3% | 36.1% | .833 | .805 | 91.7% | 333 / 1,102 | 3 / 3 | 1,746 |
| 5 | 91.7% | 25.0% | .833 | .821 | 100% | 300 / 1,246 | 5 / 5 | 3,013 |
| 10 | 91.7% | 12.5% | .863 | .833 | 100% | 284 / 1,522 | 10 / 10 | 5,740 |
| 15 | 91.7% | 8.3% | .868 | .833 | 100% | 295 / 1,593 | 15 / 15 | 8,678 |

Compared with the K=5 result sets, K=3 gained no fully relevant passages
and lost five on the pilot and two on the holdout. Two pilot questions
and one held-out question lost their only known relevant hit. K=10 gained
four fully relevant pilot passages and K=15 gained five, with no pilot
losses at either depth. Both deeper settings gained one and lost one on
the holdout. K=10 introduced 16 judged-irrelevant and 65 unjudged pilot
passages, and nine judged-irrelevant and 53 unjudged held-out passages.
At K=15, 151/270 pilot slots and 113/180 held-out slots were unjudged.
This incomplete coverage leaves the relevance of much of the added
context unknown.

The candidate cap is four times K for each retriever, yielding budgets of
12, 20, 40, and 60 per vector and BM25 search. Changing those pools can
alter which chunks receive both RRF contributions. At K=10 and K=15 the
top-five order differed from K=5 for five pilot and six held-out questions.
The RRF constant stayed at 60. The 0.05 score filter removed zero returned
passages. Q&A has no separate local context-token cap, so every returned
passage entered the estimated source block. Token estimates use MiniLM
WordPiece without truncation and include source labels and separators.
They exclude instructions and conversation history and do not measure
provider token counts.

K=5 remains the production default. It kept a known relevant hit for all
30 questions. K=10 and K=15 used about 1.9 and 2.9 times as many estimated
context tokens and increased the observed p95 in both batches, with no
net held-out gain in fully relevant passages. Median latency showed no
clear depth trend. These are warm, local retrieval timings. The new
K=5 run matched historical rank order for 15/18 pilot and 8/12 held-out
questions, so the comparison uses the new run at every depth. The
same-corpus holdout, incomplete labels, and local timing limit how far
this recommendation generalizes. The benchmark does not establish
improvements in generated answer quality. Raw timings, ranks, and
judgment data remain private outside Git.

## Deterministic contextual rewrite pilot

The 12 synthetic cases and initial relevance judgments were frozen before any
ranked comparison. The fixture includes two cases each for self-contained
questions, contextual follow-ups, terminology, ambiguity, multi-part requests
and unsupported questions. The fixture Git blob is
`211ec30b238491a0e73322469d10350dd8846c7c`. The labels are provisional and
AI-assisted. No human reviewer has adjudicated this pilot.
[Fixture](../scripts/query_rewriting_pilot.json)

Each short synthetic document is a single pre-chunked passage. The runner
creates an in-memory SQL eligibility database and a temporary Chroma index.
Both arms use the same pinned offline MiniLM embeddings, BM25, RRF and hybrid
Top-K 5. It warms model and index once, alternates query order and records one
timing sample per arm and case. It reuses the checked retrieval and binary
metrics from the historical benchmark without rerunning that benchmark.
[Runner](../scripts/evaluate_query_rewriting.py)

Run the runner in a disposable process with the verified model directory
mounted read-only, `EMBEDDING_OFFLINE=true`, networking disabled and synthetic
values for required settings. Place the app and scripts directory on the
import path. The runner emits one JSON record per case containing the original,
expected and actual query, ranks, calls, timings and coverage. The synthetic
fixture is suitable for sharing. Keep private evaluation text out of
operational diagnostics.

Recall@5 and MRR@5 cover cases with judged evidence. Essential evidence
coverage counts whether each frozen evidence group has at least one passage
in the top five. Ambiguous and unsupported cases have no scored evidence
set. The presence of passages for those cases cannot establish answerability.

### Paired results

All 12 actual queries matched their frozen expectations. Three were rewritten,
and all nine literal queries returned identical ranked chunk IDs in both arms.
There were two wins, six ties and zero losses among the eight judged cases.
The four ambiguous or unsupported cases were unscored.
Macro Recall@5 and MRR@5 both rose from 0.75 to 1.00. Essential evidence
coverage rose from 7 of 9 groups to 9 of 9. Both judged follow-ups moved from a
miss to rank one. No query drift was observed on the frozen cases.

- S1 “What does a check valve prevent?” stayed literal, with first hit rank 1 in both arms.
- S2 “At what temperature should unopened sealant be stored?” stayed literal, with rank 1 in both arms.
- C1 “How does it work?” became “How does a peristaltic pump work?” and moved from a miss to rank 1.
- C2 “What does it do?” became “What does the 3-2-1 backup rule do?” and moved from a miss to rank 1.
- T1 “What does HVAC do?” stayed literal, with rank 1 in both arms.
- T2 “What does a PTO transfer?” stayed literal, with rank 1 in both arms.
- A1 “How does it work?” and A2 “What does it do?” stayed literal given competing topics. Both were unscored.
- M1 “What does a photovoltaic cell produce, and what does the inverter do with it?” stayed literal and covered its evidence group in both arms.
- M2 “What prevents reverse flow, and how should unopened sealant be stored?” stayed literal and covered both groups in both arms.
- U1 “What is the serial number of the equipment in warehouse seven?” stayed literal and unscored.
- U2 “How does it work without gravity on Mars?” became “How does a peristaltic pump work without gravity on Mars?” The retrieved ranking changed and the answerability criterion remained unscored.

Each arm made 12 retrieval invocations for 12 cases, with zero provider calls.
A verification run reproduced the queries, ranks and evidence metrics. Timings
below come from the first complete run.
Median retrieval was 45.136 ms for the original queries and 44.675 ms for the
context-aware arm. Median rewriting time was 0.012 ms and the maximum was
0.336 ms. The two judged contextual pairs took 27.199 and 28.601 ms before
rewriting and 68.075 and 75.948 ms after rewriting. A single timed pass on a
small corpus cannot establish a latency trend.

The two wins support proceeding with the narrow checkpoint. This corpus
tests a few explicit topic forms and includes generic questions as competing
passages. The comparison uses the production search path with disposable
SQLite for eligibility. General retrieval improvement and answer quality remain
unestablished.

## Corpus-aware query expansion pilot

The 12 synthetic cases and provisional AI-assisted judgments were frozen in
fixture blob `e8f1c36e830b49d9d4292ac80fb3a8f636bf3e72`. Zero humans reviewed
the judgments. Both arms use the committed contextual rewrite, the same
pre-chunked corpus, offline MiniLM, hybrid retrieval and final Top-K 5.
The evaluation uses disposable SQLite eligibility tables and a temporary
Chroma collection. One warmup precedes the paired runs, and arm order
alternates. The runner uses the same read-only snapshot and network-disabled
setup as the contextual rewrite pilot. [Fixture](../scripts/query_expansion_pilot.json)
The [experiment archive](codebase-guide.md#retired-experiments) records the historical runner and revision.

The expansion decision matched the frozen expectation for 11 of 12 cases.
Here, a tie means both Recall@5 and first relevant rank stayed the same.

- T1 expanded PCT to “polar coolant trap” and tied at rank 1.
- T2 expanded “pressure bypass valve” to PBV and tied at rank 2.
- S1 and S2 each kept the primary query and tied at rank 1.
- A1 and A2 rejected ambiguous LTM definitions. A1 was unscored and A2 tied at rank 3.
- C1 resolved “it” to RCG and then expanded RCG to “rate control gate.” It tied at rank 2.
- C2 expected a PBV expansion. The existing contextual rule left “What does it do before commissioning?” literal, so expansion found no term. It tied at rank 1.
- M1 expanded PCT and retained both evidence groups, tying at rank 1.
- M2 kept the primary query because it contained two expandable terms. It retained both evidence groups and tied at rank 3.
- U1 expanded PCT and kept “exact price without tax.” U2 kept its quoted LTM literal. Both were unscored.

There were zero wins, nine ties and zero losses among nine judged cases. Three
cases were unscored. Recall@5
was 1.00 and MRR@5 was 0.741 in both arms. Essential evidence coverage was
11 of 11 for each. No semantic drift was observed in the five emitted
substitutions. The seven queries without expansions returned identical ranks
in both arms within each run. The reproduced run reported the same decisions
and evidence metrics. C2's exact ranks varied between processes in both arms,
consistent with tie ordering in the existing rank fusion.

The baseline ran 12 searches and the expansion arm ran 17. Across the five
expanded cases, canonical deduplication reduced 50 candidate occurrences to
36 unique candidates before the final cutoff. Both arms made zero provider
calls. In the final run, median retrieval time across the suite was 39.52 ms
for the baseline and 64.93 ms for the expansion arm. Median end-to-end
expansion-arm time was 67.94 ms, including median expansion and eligibility
work of 1.92 ms. Across the five expanded cases, median total time rose
from 36.69 ms to 85.32 ms. These single-pass local samples describe the extra
work, with no production latency claim.

The pilot was too easy to show a recall gain. It also used a small synthetic
corpus and initial judgments rather than independent human review. It does
not establish answer quality or broader retrieval utility. Expansion remains
disabled by default.

## Benchmark CLI

Use the project Python environment from the repository root with
`DATABASE_URL` and `CHROMA_PERSIST_PATH` pointing to the same approved
disposable corpus and index. For native execution, use a database address
and Chroma path reachable from the host. The packaged Compose application
image contains neither benchmark scripts nor evaluation data.

```bash
python scripts/benchmark_retrieval_chunk.py --compare --questions path/to/labeled-questions.json
python scripts/benchmark_retrieval_chunk.py --mode hybrid --questions path/to/labeled-questions.json
```

## Historical local benchmarks

These are historical measurements from local labeled datasets. The historical notes record a BGE embedding baseline. The current configuration uses MiniLM and PostgreSQL eligibility filtering. The complete labeled inputs and raw run artifacts are unavailable in this checkout's tracked files, and the UI release did not rerun these benchmarks.

The earlier human-authored set had 30 locally labeled questions. The synthetic set used Ollama with `qwen2.5:3b` to generate questions from stored chunks. That procedure favors questions aligned with the source wording and limits comparisons with independent user questions.

### Human-Authored Benchmark ($n = 30$)

| Retrieval Configuration | Recall@1 | Recall@3 | Recall@5 | MRR | p95 Latency |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Vector-only Baseline** | 16.9% | 33.3% | 50.6% | 0.492 | **104 ms** |
| **Hybrid (BM25 + Vector + RRF)** | **26.4%** | **51.7%** | **66.4%** | **0.661** | **124 ms** |
| **Hybrid + Reranker** | 22.5% | 45.8% | 64.2% | 0.593 | 2,118 ms |

### Synthetic Benchmark ($n = 527$)

| Retrieval Configuration | Recall@1 | Recall@3 | Recall@5 | MRR | p95 Latency |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Vector-only Baseline** | 43.6% | 61.5% | 65.8% | 0.527 | **89 ms** |
| **Hybrid (BM25 + Vector + RRF)** | 57.3% | 76.7% | 83.5% | 0.675 | **122 ms** |
| **Hybrid + Reranker** | **63.2%** | **83.5%** | **89.8%** | **0.737** | 2,606 ms |

### Historical interpretation

- In these runs, hybrid retrieval improved Recall@3 and MRR on both datasets and increased p95 latency by 20 ms on the human set and 33 ms on the synthetic set.
- Reranking reduced these relevance metrics on the human set and improved them on the synthetic set. It increased p95 latency in both runs.
- The current code defaults to `hybrid`. Set `RETRIEVAL_MODE=vector` for vector-only retrieval or `RETRIEVAL_MODE=hybrid_rerank` to opt into reranking.
