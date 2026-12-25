# Engineering log

This log records decisions, experiments, and verification as they happened.
Test counts and deployment observations apply to the milestone where they
appear. See the [architecture guide](../architecture.md) for the current design.

## Release 3 manual acceptance and feature freeze

Manual acceptance is complete and feature work is frozen. The operator
confirmed that the PDF viewer opened without flickering and that manual PDF
and physical-page selection for Figure 4 returned Politics & Policy at 15%
and Religion & Culture at 13%. Automatic figure retrieval remains sensitive
to question phrasing. Manual PDF and page selection is the accepted fallback.
Printed OCR passed manual acceptance. Handwriting OCR remains a limitation.
LLM answers can vary in wording and completeness, so the accepted chart
answer does not establish repeatability across questions or runs.

Automated verification is separate from manual acceptance. The Figure 4
candidate passed 39 focused tests and selected physical page 5 offline.
An isolated Chrome check against the actual local application opened the
existing PDF from ordinary and visual citations, checked page switching,
zoom, fullscreen, reopening and a second PDF, and confirmed that the
highlight stayed aligned. The separate follow-up working-tree changes
passed 61 focused backend tests and 10 disposable integration tests.

The earlier startup failure during a Release 3 rollout remains unexplained.
A later instrumented rollout reached readiness in 26.5 seconds against a
95-second budget. All three health endpoints returned HTTP 200 internally
and over host loopback, and request IDs matched completion logs. The
PostgreSQL identity, schema revision, saved records, uploads and Chroma
checksums were preserved. The earlier failure's cause was not established
by the successful rollout.

The earlier local deployment ran the audited `incite:release3-8fa3b2c` image
with the caption-guided figure detection fix. Vite served the working-tree
PDF reader for that manual acceptance. The final implementation commit,
`29e9748ae0f00a021017a41c35eed0f1fd215991`, now supplies the committed Vite
reader and the audited `incite:release3-29e9748` backend image
(`sha256:b3ced100bb1e60662fc1898eb74b00caaca19727b171fddeb2dbc46ccdcc341f`).
The image retains the earlier audited layers and adds only the three
committed backend files. The audit matched all 75 packaged runtime files
to Git, accounting for Windows line endings in inherited files.

The final candidate reached disposable readiness in 30.6 seconds with
provider access disabled. A fresh coordinated backup passed a disposable
PostgreSQL restore, database fingerprint and archive checksum comparisons,
and Chroma and full-text index integrity checks. The final app-only rollout
passed pre-start and post-start mount checks, reached readiness in 19.0
seconds against the 95-second budget, and took 211.6 seconds from quiescence
to verified readiness. All three health endpoints returned HTTP 200
internally and from the host, and their request IDs matched completion logs.
The live backend files matched the audited image, and Vite served the
committed canvas and scrollbar fixes. PostgreSQL identity and schema
revision `f6a7b8c9d0e1` stayed unchanged. Existing collection, PDF and saved
history reads passed. Database fingerprints, including evidence manifests,
and the upload and Chroma checksums matched. The prior image remains
available for rollback.

Release 3 is closed under the feature freeze. Manual acceptance predates
the final backend rollout. The prompt and context fixes have automated
coverage, and the live image contains the verified code. No provider calls
were made during the final rollout, and live answer completeness on that
image remains unverified.

Hybrid retrieval with Top-K 5 remains the default. Query expansion,
reranking and answer verification remain disabled by default.

## Release 3 manual acceptance follow-ups

Chrome reproduced the PDF blink from both a page-only citation and a visual
citation on the same long synthetic page. With a classic scrollbar, the
observed reading width changed from 1214 to 1197 pixels when the first canvas
made the page scroll. The resize effect removed the visible canvas while its
replacement rendered. That removal hid the scrollbar and temporarily
restored the earlier width. The page-only case reproduced the same width
change without a visual overlay. The reader now reserves scrollbar space and
keeps the rendered page visible until the replacement canvas and its
projected overlay can be committed together. Obsolete renders remain
cancelled and released.

In the manual Figure 4 answer, the vision model supplied the combined 28%
without identifying Politics & Policy at 15% and Religion & Culture at 13%.
The single vision prompt now requests named individual values with their
units and clearly labeled combined totals when included. Model, request
budget, response schema and source rules are unchanged. This is a prompt
improvement. Live answer completeness has not been rechecked.

The standalone rubrics question used its literal text for retrieval. The
normal Q&A prompt still prepended the earlier visual question because it
included recent user turns indiscriminately. An offline mock reproduced
the topic switch when that earlier question appeared in the prompt. The
original live reply cannot be attributed to a single input with certainty.
Standalone Q&A now omits earlier questions. Explicit follow-up wording
still receives the bounded user context and uses the existing conservative
rewrite where applicable. Assistant messages and old citation excerpts
remain outside generation context. Prompt history gating uses wording
heuristics, so an implicit follow-up may need to name its topic.

The temporary Vite production build and isolated Chrome regression passed.
Opening either citation painted one canvas with no subsequent blank frames.
Real PDF.js checks also covered the highlight, page navigation, zoom, fit
width, fullscreen, narrow resizing and preservation of an unsent draft.
Chrome sent the standalone question after a figure turn with the current
question and session ID and no visual payload.

The focused backend run passed 61 tests. Ten disposable PostgreSQL 16 and
Chroma cases passed with external HTTP blocked and ingestion embeddings
stubbed. The synthetic PDF was retrieved and cited before deletion. Logical
deletion excluded it even with the original vector still indexed. A
contextual follow-up produced no new citations and never reached generation.
The same PDF was then uploaded again and retrieved and cited under its new
document UUID. The running service and user documents were untouched.

## Compact numbered figures in visual Q&A

Release 3 manual acceptance exposed two problems on physical page 5 of the
Chart-MRAG research paper. PyMuPDF 1.24.10 extracted the Figure 4 caption in
the right column, 9.1 PDF points below a single embedded raster image. The
pie, percentages and legend are all in that image. The page's four drawing
items formed no vector figure candidate. The image occupied 3.52% of the
page, so the 4.5% area gate rejected it before caption association, even
when the user picked the page manually. The two-column layout did not split
the image or its legend.

An offline replay of the two questions used the audited runtime, pinned
MiniLM model, a verified temporary Chroma copy and read-only document
eligibility metadata. With hybrid Top-K 5, page 5 ranked first for the
highest/lowest-domain question and fourth for the two-domain percentage
question. The second query therefore also missed the three-page inspection
limit. Visual discovery now prioritizes caption-like references to the
requested figure among the same retrieved pages. The PDF still supplies
the authoritative caption and crop. An explicitly named figure must
match its local caption number, and tied matches still abstain.

The 2.5% minimum applies only to raster candidates with a single aligned,
numbered caption matching the question. Generic selection and vector
candidates retain the 4.5% gate. The compact crop includes the entire
raster and stops before the caption, which remains separate text. Existing
crop bounds, provider consent, document eligibility, and provenance checks
still apply. Number-based prioritization is limited to the existing
retrieval results. Manual document and physical-page selection is available
when retrieval misses the page. Detached legends or unclear caption
associations can still require abstention. Printed OCR passed manual
acceptance. Handwriting remains outside the current Tesseract support.

Both questions selected physical page 5 through corrected offline
discovery, and manual selection produced the same 538 × 327 pixel crop.
Visual inspection confirmed the pie, percentages and all eight legend
entries fit inside the crop. All 39 visual Q&A tests passed, including the
new compact-raster and page-priority cases and the existing raster, vector,
diagram, consent and deletion checks. The replay issued no provider requests.

## Release 3 rollout blockers

A fresh coordinated recovery point on the separate recovery drive passed
a disposable PostgreSQL restore, row-fingerprint comparison, upload and
Chroma checksums, and Chroma and FTS integrity checks in the deployment
runtime. The live database advanced from `e5f6a7b8c9d0` to
`f6a7b8c9d0e1`. Existing record counts and fingerprints matched, and the
new evidence-manifest column was nullable. The later container identity
check stopped rollout. An image-only rollback restored Release 2 and all
three health endpoints without changing the PostgreSQL container or
downgrading the database. The measured maintenance window was 142.8 seconds.

Docker events confirm the approved Release 3 image started, Chroma used
the expected writable named volume, and the expected model volume was
read-only. Docker does not retain the uploads bind in its named-volume
events. The removed candidate was never fully inspected into the recovery
journal. The exact failing field remains unconfirmed. An unstarted probe
using the original Compose file chain matched the previous raw mount
comparison, including ordering-independent equality, and Windows identified
the uploads bind as the intended host directory. The probe also matched
mount modes and propagation. This confirms the reproducible configuration
without assuming the failed deployment was a false positive.

The old check reported image and mount differences as one error and
compared host paths as raw strings. The rollout verifier compares verified
host bind identities, handles recognized Docker Desktop Windows path
representations, and still checks destination, mount type, volume identity,
daemon source, access mode, propagation and relevant options. It saves the
candidate's mount inspection and allowlisted diagnostics before a failed
container can be removed. Verify the created container before starting it,
then check the running container and capture any failure before rollback.
See the [rollout procedure](../docker-engineering-guide.md#10-safe-rebuild-rollout-and-rollback).

Release 2 also returned HTTP 500 for one saved conversation. History
response validation required `citations.*.excerpt` for every item, and
30 citations in that conversation lacked the field. The record
fingerprints showed that the rollout had not changed the saved messages.
History now serializes missing excerpts as null and the Sources panel
says the excerpt is unavailable. Document IDs, physical pages, and
available text are preserved, as are both manifest versions. New answer
responses still require a string excerpt. No historical data was updated.

The 46 focused history, visual Q&A and provenance tests exercised mixed
history through the authenticated route,
preserved both manifest versions, and rejected invalid metadata and new
citations without an excerpt. Chrome verified the unavailable-excerpt
notice and opened the original page in the real PDF.js reader. The
production frontend build passed, with the existing lazy PDF.js warning.
The verifier accepted the unstarted Release 3 Compose probe. Its 14
regression tests cover equivalent Windows paths, reordered mounts, changed
sources and access modes, and redacted evidence capture on failure.

## Region-level visual citations

The reader now highlights the original rectangle sent to the vision model.
The server derives it from the existing version-2 manifest for live answers
and saved history. It projects only the figure ID, rectangle and coordinate
convention alongside the existing document and physical-page fields. The
browser verifies that ID against the authenticated PDF bytes before drawing
the overlay. Missing, malformed and mismatched regions preserve page-level
navigation. Neither the PDF nor historical database records are modified.

The overlay uses CSS pixels from the PDF.js viewport, keeping the output
independent of the canvas backing-buffer resolution. See the [coordinate
and lifecycle notes](../architecture.md#region-level-visual-citations). The
highlight establishes which figure region was sent. It does not verify
claims in the answer.

The focused visual Q&A and provenance run passed 40 tests. Headless
Chrome rendered synthetic vector and raster figures in PDF.js and compared
all four overlay edges with canvas pixels within two CSS pixels. The checks
covered a blank leading page, same-page figure switching, a rotated
non-default CropBox with UserUnit scaling, zoom, fit width, fullscreen,
a 390 px viewport, rapid navigation, restored sources and draft preservation.
Invalid bounds, an invalid ID, changed PDF bytes and text citations stayed
page-only. The production build passed with the existing lazy PDF.js
chunk-size warning. Physical mobile browsers and assistive technologies
were outside this check.

## Text-guided visual Q&A

The opt-in chat path uses hybrid text retrieval to locate PDF figure pages,
then PyMuPDF renders a single candidate region for a dedicated vision call.
Explicit PDF and physical-page selection covers a missing search match.
The backend requires per-message consent and leaves the feature disabled
by default. JSON responses can cite only the supplied figure label.
A new version-2 record in the existing manifest column records PDF and
crop hashes and the canonical region. It leaves the version-1 text
verifier unchanged. See [architecture](../architecture.md#text-guided-visual-qa)
for limits, coordinates and deletion boundaries.

The initial focused run passed 118 tests, covering visual PDF handling,
Groq transport, text evidence manifests, layout and tables. Mocked HTTP
confirmed the visual route uses the Groq Chat Completions endpoint and
never retries a redirect, a missing model or a rate limit.

The browser regression uses local synthetic responses. It checks normal
request shape, consent gating, explicit page selection and the figure
source card. The production build passes with the existing PDF.js
chunk-size warning. Backend visual tests render actual synthetic PDFs and
use temporary SQL with a mocked retrieval candidate list and mocked
inference. The deletion tests exercise eligibility rechecks. SQLite
does not establish PostgreSQL row-lock behavior under concurrent load.

Disposable PostgreSQL validation caught a response handoff mismatch. The
Groq SDK returned a completion envelope while the visual service expected
its message. The adapter now unwraps the message and rejects missing or
truncated completions. After the fix, 88 focused visual and provider tests
passed. The disposable run also verified that a separate transaction could
commit document deletion during a mocked provider wait. The visual result
was suppressed and historical version-1 text evidence still resolved.

A separately authorized live smoke test used three frozen synthetic
payloads on `qwen/qwen3.8-27b`. Production ingestion, candidate selection,
rendering, response parsing, and persistence ran with disposable PostgreSQL
and Chroma. An isolated relay checked the exact approved request digests
and sent each body once, at least 65 seconds apart, without retries,
redirects, or fallback. The pacing guard paused the run before the second
send. It resumed for the two unsent cases, preserving the first reservation.

| Fixture | Live result | HTTP | Input / completion tokens | HTTP latency |
| --- | --- | ---: | ---: | ---: |
| Vector chart, physical page 1 | Correct value of 8, with rpm omitted from the reply | 200 | 888 / 41 | 593 ms |
| Raster temperature graph with a distractor, physical page 2 | Correct peak month, returned as Mar | 200 | 1,905 / 41 | 657 ms |
| Labeled-arrow technical diagram, physical page 3 | Correct direct destination, Filter | 200 | 1,657 / 35 | 469 ms |

The production parser accepted all three responses. Each used the supplied
`V1` label, cited the expected document UUID and physical page, and saved
a version-2 manifest whose hashes matched the PDF and exact crop bytes.
Citations were also restored from history. Raw requests, responses, and
images remain private. The live run demonstrates reasoning on these three
readable figures. The earlier mocked tests cover failure-handling cases.
This small smoke test provides no estimate of overall visual accuracy,
abstention quality, or robustness on private or complex documents.

## Docling proof of concept and table ingestion decision

Docling Slim 2.159.1 ran in a disposable Python 3.11.18 environment with CPU
PyTorch 2.16.0, Heron, TableFormer Accurate and English Tesseract. Public
weights were provisioned before conversion. All seven synthetic fixtures
completed with container networking disabled. The application environment
and Docker configuration stayed unchanged.

- Single column. Both paths preserved text and order. Docling split the
  paragraphs and classified both the title and Methods as section headers.
- Two columns. Both read left before right. Docling classified the title as
  text and carried the left-column heading into right-column chunk metadata.
- Scan. Both Tesseract paths recognized the sentence exactly. Docling added
  page-1 geometry. Orientation detection warned on the short fixture.
- Bordered table. Docling preserved the 4-by-3 grid and numeric strings. It
  omitted a cell object for the blank and did not mark the first row as
  headers. The chunker used column positions for values. PyMuPDF's line
  strategy returned explicit header names and an empty cell.
- Borderless table. Docling retained the units and gave each row as plain
  text, without a table. PyMuPDF's line strategy found no grid. Its text
  strategy lost a unit and inserted empty rows.
- Merged header. Docling captured the horizontal span and lower-level
  header flags, but missed the vertical span that PyMuPDF showed in the
  geometry. Its chunk still used numeric column positions.
- Table with surrounding prose. Docling retained both paragraphs and the
  caption in order, with the caption labeled as text. Both preserved
  physical page 2 after a blank page.

On a two-CPU container, the installed environment occupied 1,834 MiB,
including its own PyTorch, and public model artifacts occupied 367 MiB.
Fresh-process initialization took 22.18 seconds. The seven conversions
took 2.66–9.63 seconds each. Peak process RSS was about 1,340 MiB, excluding
child processes. These are single-run observations, without production
load or a compressed image-size comparison.

The tested Docling Core 2.110.0 requires pydantic-settings 2.14 or newer,
while InCite pins 2.5.2. The isolated stack also used newer PyTorch,
Pydantic and NumPy. Conversion and chunking extras supplied SciPy, Rtree
and Tree-sitter. Docling code is MIT, Heron is labeled Apache-2.0, and the
pinned TableFormer model card identifies CDLA-Permissive-2.0. The proof of
concept did not measure retrieval quality, scanned-table accuracy,
multimodal behavior or viewer alignment.

InCite will retain PyMuPDF and recognize simple bordered tables. On these
fixtures, Docling's structured geometry did not justify replacing the
standard parser or maintaining a second production pipeline. This choice
reflects the current scope and sample. The isolated artifacts are retained
outside the repository.

## Bordered digital table ingestion

The PyMuPDF line strategy now replaces a single unambiguous digital grid
with labeled row groups. A native-text and geometry check gates the
replacement. Header labels and original number strings stay together.
Empty cell positions, repeated rows and prose outside the table are
preserved. Unsupported detections and rows that exceed the chunk budget
use existing extraction. The pinned table detector uses shared buffers and
changes global glyph-height mode, so ingestion serializes native text
extraction and table processing and restores the mode on failure.

The final local run passed 25 focused tests and skipped the real Tesseract
check on the host. The disposable container run passed eight table tests,
seven OCR tests including real Tesseract, and a PostgreSQL/Chroma ingestion
and retrieval check using the offline MiniLM snapshot. That check retrieved
East's `3.125` reading with its temperature label and physical page 2
from a PDF with a blank first page. It verified the document UUID and
canonical chunk IDs. A ninth table test for an oversized grid passed in
the final local run. The existing Chroma telemetry warning appeared and
did not affect the check. No live provider or Docling run was needed.

Final review added a fallback for literal row separators and the empty-cell
marker in source cells so their contents cannot be confused with the
structured row syntax. All ten table tests passed in the focused rerun.

## Conservative two-column PDF extraction

The pinned PyMuPDF 1.24.10 interleaved a staggered synthetic two-column page
in both native and coordinate-sorted extraction. Ingestion now uses
positioned blocks to accept clear two-column pages and preserve their block
breaks in chunks. The original native string remains the fallback whenever
the geometry or text integrity check fails. PyMuPDF provides sufficient
geometry for this scope without introducing Docling or its model assets.
Physical pages, chunk IDs and the OCR path retain their existing contracts.

Ten synthetic layout tests and six OCR contract tests passed locally. The
host lacked Tesseract, so the real scan test ran in the existing disposable
OCR image with the current extraction and OCR modules mounted read-only.
All seven OCR tests passed in that container. These checks establish
functional behavior on the fixtures. General layout accuracy and retrieval
improvements were not measured.

## Selective local OCR

Previously, upload preflight rejected scan-only PDFs and a mixed document could become ready with scanned pages omitted. Structural validation now admits scans. The worker uses PyMuPDF to preserve native text and render eligible textless pages. The English Tesseract CLI runs offline and can be terminated independently on timeout. Its output follows the existing chunk, embedding and citation path. The [architecture guide](../architecture.md#selective-scanned-page-ocr) describes detection, resource limits and deletion checks.

The disposable Linux candidate passed six extraction and subprocess checks and five worker integration checks using PostgreSQL 16, embedded Chroma and the read-only MiniLM snapshot. Real OCR recovered the printed synthetic sentence exactly. Hybrid retrieval ranked the expected chunk first and the public citation formatter returned physical page 1 for the scan-only PDF and page 3 for the mixed PDF. Other checks covered blank pages, failure cleanup after a batch write and deletion during OCR. No provider participated. The existing Chroma telemetry warning appeared during the successful checks.

Final review corrected NUL removal from OCR output so recognized text is safe to store in PostgreSQL. The focused extraction and subprocess tests include a regression check for this path.

Two recognition calls took 0.55 and 0.75 seconds on the small synthetic page. Docker reported 104 MB for the OCR package layer. These observations describe this fixture and image only. Handwriting, layouts, image text on native-text pages and real-world recognition accuracy remain unverified.

## Milestones

- [Ready-only retrieval and chat history](#phase-1a--ready-only-retrieval)
- [Disposable PostgreSQL and Chroma verification](#phase-1a--postgresql-and-chroma-verification)
- [Durable deletion and recovery](#reliable-deletion-foundation), merged in PR #1
- [Unused AI dependency cleanup](#unused-ai-dependency-cleanup), merged in PR #2
- [Native Chroma vector retrieval](#native-chroma-vector-retrieval), merged in PR #3
- [Native Groq provider](#native-groq-provider), merged in PR #4
- [LangChain Core removal](#remove-langchain-core), merged in PR #5 with 131 unit and 33 integration tests passing

## Phase 1A — Ready-only retrieval

Stale Chroma entries could supply text after their SQL document had been deleted or before ingestion finished. All chat intents now receive evidence from a shared PostgreSQL eligibility check. [ADR 001](../decisions/001-postgresql-document-eligibility.md) explains the decision and the alternatives.

- `app/repositories/document_repository.py` queries candidate IDs, collection, and ready status in one SQL statement.
- `app/services/retrieval_service.py` gates all retrieval modes, refills from bounded candidates, and uses verified filenames for citations.
- `app/services/chat_service.py` reuses the existing insufficient-context response across intents. `scripts/benchmark_retrieval_chunk.py` uses the revised citation builder.
- `tests/test_document_eligibility.py` adds 13 regression tests. `tests/test_reranker.py` supplies eligible document rows to the existing ranking fixtures.

**Verification.** Before the fix, the initial 11 tests exposed deleted text reaching QA and processing text reaching reranking. After the fix, all 77 tests completed with zero failures and zero skips in an offline runner. That count includes 13 new tests and 64 existing tests. The eligibility tests use actual SQLAlchemy queries on disposable in-memory SQLite and mocked search and model calls. The local runner supplied import stand-ins for missing `pydantic-settings`, Chroma, LangChain Chroma, and Sentence Transformers. Native focused discovery stopped on the missing `pydantic-settings` import. No live PostgreSQL, Chroma, or provider integration was exercised. In a configured environment, the focused command is `python -m unittest discover -s tests -p test_document_eligibility.py`.

**Cost and limits.** The eligibility batch adds one SQL read for a nonempty candidate pool. Overfetch can increase the vector payload and BM25 hydration work. This phase measured no search latency or production load. The bounded pool can be exhausted by stale hits, and an eligibility read can race later deletion. Complete database outages can also prevent chat persistence.

**Phase 1B.** Define when a document becomes unavailable, coordinate with in-flight ingestion, and make PostgreSQL, Chroma, filesystem, and BM25 cleanup retriable. Define how historical messages and stored citations should be handled after deletion.

### Follow-up — Historical prompt context

Stored assistant replies could reach all three prompt builders independently of ready-only retrieval. Citations contain display fields, and query logs record retrieved candidates. Those records cannot establish the provenance of all claims in an old reply.

- `app/repositories/chat_repository.py` reads only the three most recent user messages for prompt context, in chronological order.
- `app/services/chat_service.py` supplies that context after session ownership and collection checks. `app/services/comparison_service.py` uses it for recommendations and to resolve comparison targets among currently retrieved documents. The UI transcript still reads both roles.
- `tests/test_document_eligibility.py` exercises stored history with SQLite and mocked model calls. Four regressions cover deleted, processing, and failed evidence across all three intents, bounded and session-scoped user context, full transcript access, and comparison references from user versus assistant messages.

**Initial verification.** The four new regressions failed before the fix. After the fix, the offline runner passed all 81 tests, including 17 eligibility tests and 64 existing tests, using the same import stand-ins described above. No Groq call was made. At that point pytest and `pydantic-settings` were missing, blocking native runs. The next section records native and integration verification.

## Phase 1A — PostgreSQL and Chroma verification

The Python 3.11.18 project `.venv` ran native pytest 8.3.5 on Windows. From the repository in PowerShell, run the unit suite with `--unit` and the integration suite with the default invocation.

```powershell
.\.venv\Scripts\python.exe -B -s scripts/run_phase1a_integration.py --unit
.\.venv\Scripts\python.exe -B -s scripts/run_phase1a_integration.py
```

The runner prints the full pytest command and provisions a fresh database per integration run. Use `--pull` if the local Docker Desktop Linux engine lacks `postgres:16`. The verified run used PostgreSQL **16.14** (Debian `16.14-1.pgdg13+1`), from image ID `sha256:be01cf82fc7dbba824acf0a82e150b4b360f3ff93c6631d7844af431e841a95c`. The runner verified the unique container, image, temporary storage, and loopback-only port. The test process matched the database name, user, major version, and PostgreSQL cluster identifier against the container before applying `alembic upgrade head` to the empty database.

The integration tests use Chroma **0.5.15** through the application’s embedded `PersistentClient` in a fresh temporary directory. The application creates per-collection cosine indexes. The fixtures seed two-dimensional vectors and use a deterministic query embedding. PostgreSQL and Chroma reads and writes, BM25 ranking and hydration, JWT authorization, and the FastAPI chat and history routes run through the application. Fake model adapters record structured Groq inputs and reranker inputs. The test environment uses synthetic credentials and blocks outbound HTTP through the application’s HTTP clients.

- **Unit suite** collected and passed all **81** tests with zero failures, errors, or skips. Pytest reported two Pydantic deprecation warnings.
- **Integration suite** collected and passed all **11** cases with zero failures, errors, or skips. Pytest reported five Pydantic deprecation warnings and one Starlette/AnyIO deprecation warning. An initial collection attempt stopped because Chroma needed a home directory. The runner now provides one inside its scratch directory.
- The suite verified ready-only vector and hybrid retrieval, eligible BM25-only hydration, rejection of mismatched Chroma metadata, eligible reranker inputs, authorized prompts and history, and refusal across QA, comparison, and recommendation when all evidence is invalid. PostgreSQL returned `22012` for a deliberately injected division by zero on the eligibility read. The application rolled back, persisted the refusal, and made no model call.
- Each run removed its disposable container and scratch directory. The model adapters, PDF ingestion pipeline, and races after the eligibility read remain outside this verification.

**Tradeoffs.** A follow-up can refer to what the user previously said when current retrieval returns eligible evidence. If only the assistant named the comparison targets, the app asks for clarification. Retrieval still uses the current question as submitted. User text can contain assertions or copied excerpts, so prompts label it as request context and use freshly retrieved excerpts for document claims. No schema change or summarization call is required. See [ADR 001](../decisions/001-postgresql-document-eligibility.md#historical-prompt-context) for the alternatives.

## Phase 1A — Pre-commit cleanup

The benchmark CLI now requires `--questions` with a labeled JSON file and validates it before loading application settings or opening a database session. Its single-mode runs, paired comparison, metrics, and Markdown report use the existing evaluation path. Historical benchmark datasets and measurements were kept separate from Phase 1A verification.

The standalone Gemini and remote-Chroma smoke script was retired because the project now uses Groq and embedded Chroma. The legacy Gemini dependencies remain pending a separate dependency review. Vector search remains the configured default, with independent hybrid RRF and CrossEncoder reranking available as options.

The final rerun passed all 81 native unit tests and all 11 PostgreSQL 16.14 and Chroma 0.5.15 integration tests, with zero failures, errors, or skips. Pytest reported the same Pydantic and Starlette/AnyIO deprecation warnings. Benchmark import and help worked without application credentials. Twelve invalid CLI inputs exited with usage errors. A synthetic retrieval adapter exercised the benchmark's single-mode run, three-mode comparison, scoring, and report. No live benchmark corpus or Groq endpoint was used.

## Reliable deletion foundation

Document and collection DELETE now commit a durable request and return
`202 Accepted` with `cleanup_pending`. Pending documents and collections
are excluded from retrieval. Archived collections reject uploads and new
chat turns. Owner-only chat history is retained. Phase 1A's prompt and
retrieval safety checks still apply. Physical cleanup remains pending.
See [ADR 002](../decisions/002-reliable-deletion-lifecycle.md) for the state
and transaction boundaries.

The disposable PostgreSQL 16.14 and Chroma 0.5.15 runner passed 82 native
unit tests (81 previous, one new) and 21 integration cases (11 previous,
10 new) with zero failures or skips. The migration upgraded a database
seeded at revision `b2c3d4e5f6a7` and preserved the ready fixture. The tests
covered authorization, duplicates, failed SQL, all retrieval modes,
retained history, and deletion during upload registration and ingestion.
Only synthetic data and fake model adapters were used. Pytest reported
two unit and six integration dependency deprecation warnings.

Both edited frontend pages passed JSX parsing. The full frontend build
could not run because no Node.js version was configured.

## Physical deletion and recovery

The FastAPI worker discovers pending requests in PostgreSQL on startup and
polls every two seconds. It removes matching Chroma vectors, invalidates
BM25, and removes the original PDF from the verified upload directory.
Only then does a short PostgreSQL transaction delete the document and its
chunk rows. Collection cleanup waits for all document rows to be removed,
then removes the collection's Chroma index and empty upload directory.
Archived collection metadata and authorized chat history remain available.

The migration adds durable attempt counts, retry times, and failed-step
labels. Retry delays start at five seconds and cap at five minutes. A
restart resumes pending work, including requests interrupted after an
external deletion. Missing artifacts count as success. Ambiguous paths,
conflicting vector identities, and unregistered files remain for manual
review. The worker does not hold a database transaction during Chroma or
filesystem I/O.

Upload, ingestion, and cleanup share a per-collection OS file lock. An
ingestion write can finish after DELETE is accepted, but cleanup cannot
finish while that writer holds the lock. The embedded Chroma deployment
supports one application process per persistent store. Before rollout,
stop old writers and apply `alembic upgrade head` before starting the
upgraded application. See [ADR 002](../decisions/002-reliable-deletion-lifecycle.md)
for transaction boundaries, retry behavior, and deployment limits.

Run both suites from the repository root in PowerShell.

```powershell
.\.venv\Scripts\python.exe -B scripts/run_phase1a_integration.py --unit
.\.venv\Scripts\python.exe -B scripts/run_phase1a_integration.py
```

The final run passed **83 unit tests** and **32 integration cases** with
zero failures, errors, or skips. Pytest reported two unit and six
integration dependency deprecation warnings. The integration runner used
disposable PostgreSQL 16.14, Chroma 0.5.15 with temporary persistence,
temporary uploaded PDFs, synthetic records, and fake model adapters. It
removed the disposable container and scratch data after testing.

The tests checked PostgreSQL, Chroma, and file contents after deletion,
including neighboring collection isolation, missing artifacts, retry after
errors before and after external operations, and a failed PostgreSQL
finalization. They exercised a Chroma write finishing after DELETE was
accepted, followed by cleanup, and recovery during a fresh FastAPI
lifespan. A separate Windows subprocess test verified OS lock release on
abrupt process exit. Full application restart and POSIX lock verification
were still open at that point.

## Cleanup scheduling and deployment verification

A busy collection reproduced starvation by occupying all 16 document slots
on repeated passes. The worker now defers busy targets for four seconds
using the existing retry timestamp. It keeps their failure count and last
error. The regression runs the actual worker with PostgreSQL, Chroma, and
temporary PDFs. The seventeenth document finishes while the original 16
remain locked. After release and expiry, the worker cleans all 16.
Against an isolated copy of `a19fdb3`, the same test failed at the expected
assertion because the seventeenth document was still pending on the next pass.

The PowerShell commands above passed **83 unit tests** and **33 integration
tests**, with zero failures, errors, or skips. Pytest reported two unit and
six integration dependency deprecation warnings. The disposable stack used
PostgreSQL 16.14 and Chroma 0.5.15.

The existing cross-process lock test passed in a Linux Docker container.
The previous Linux check also verified release after `SIGKILL`. The previous
Windows Uvicorn crash test terminated the app after vector and PDF removal
and before SQL finalization. Restart completed cleanup against the same
disposable stores and preserved neighboring artifacts. Graceful shutdown
waited for its active pass. Full Linux application crash recovery and a
kill during a Chroma operation remain unverified.

The image command pins one worker even with `WEB_CONCURRENCY=4`. A BuildKit
probe copied a synthetic context and confirmed 25 private or generated paths
were excluded and 11 intended paths were retained. The full backend image
dependency build was outside this check. The deployment guide now places
backup and migration confirmation before startup, followed by readiness and
cleanup verification. No existing database was migrated.

## Unused AI dependency cleanup

Removed four unused requirements: `langchain`, `langchain-community`,
`langchain-google-genai`, and `google-genai`. No active import used those
packages. The installed Community package depended on the LangChain
metapackage, and neither is required by the Chroma or Groq adapter.
The existing adapter pins and their shared transitive `langchain-core`
remain in place. The runtime declaration count fell from 24 to 20.
The Python requirements have no lockfile to regenerate. See
[ADR 003](../decisions/003-remove-unused-ai-dependencies.md).

A fresh Windows Python 3.11.18 environment resolved and installed 135
runtime distributions from those 20 declarations, excluding the virtual
environment's bootstrap tools and the separate pytest install. The four
removed packages were absent. The install retained `langchain-chroma`
0.1.4 and `langchain-groq` 0.3.2 and resolved `langchain-core` 0.3.86
and `groq` 0.37.1. Both `pip check` runs passed, before and after
installing pytest 8.3.5. The uncached Windows install took about 29 minutes
on this machine. No comparable baseline install was timed.

Offline smoke checks exercised the Chroma vector adapter and plain and
structured Groq adapter calls with fake inputs and an in-memory HTTP
transport. All eight utility modules present in the checkout imported,
including the local benchmark tools. The chunk benchmark's `--help` ran
successfully. Dataset workflows and live model calls were outside this
verification.

The two project runner commands above passed **83 unit tests** and
**33 integration tests** in the clean environment, with zero failures,
errors, or skips. Pytest reported two unit and six integration dependency
deprecation warnings. The integration runner used PostgreSQL 16.14 and
Chroma 0.5.15 in disposable storage and removed its container.

## Native Chroma vector retrieval

The preceding MiniLM comparison used identical query vectors against the same
temporary cosine collection. All 19 rows matched in order, text, normalized
metadata, canonical chunk IDs, and raw distances. The maximum distance
difference was zero. The production vector query now uses the same native
SDK as ingestion and BM25 hydration. It calls the existing read-only
collection lookup, obtains a query vector from the shared MiniLM model, and
converts the first query batch to the existing `(Document, distance)` pairs.

The retrieval service is five source lines shorter, including comments.
The refactor removes the adapter factory and makes the native result conversion
explicit. It keeps the canonical metadata-derived ID, the existing
missing-collection and malformed-text behavior, and the ranking, eligibility,
and citation logic. Core's `Document` and embedding interface remain available.
The benchmark still reconstructs the same IDs, and local scripts that check
`isinstance(result, Document)` retain that type contract. The Groq adapter is
unchanged. See [ADR 004](../decisions/004-native-chroma-vector-retrieval.md).

Removing `langchain-chroma` drops one installed distribution. NumPy and
LangChain Core already existed in the dependency graph. Their previous
compatibility bounds are now explicit so removing the Chroma adapter does
not widen the version ranges. In the previous Windows environment, the
removed adapter accounted for 45,858 bytes of recorded non-bytecode package
files. No application latency or image-size comparison was performed.

Six permanent tests exercise the production function against disposable
Chroma with deterministic vectors. A separate side-by-side check ran the
production function and the old 0.1.4 adapter against the same real index.
The tied and oversized results, canonical IDs, null metadata, empty and
filtered results, and missing-collection behavior matched. Both paths
raised a `Document` validation error for a vector without stored text.
The eligibility tests also check citation scores in all three modes.

A clean Windows Python 3.11.18 install resolved 134 runtime distributions
from 21 direct declarations, excluding bootstrap and pytest packages.
The preceding clean install resolved 135 from 20 declarations. Core and
NumPy are now declared directly, and `langchain-chroma` is absent. The
resolved versions were Chroma 0.5.15, LangChain Core 0.3.86,
`langchain-groq` 0.3.2, Groq 0.37.1, NumPy 1.26.4, Torch 2.4.1+cpu, and
Sentence Transformers 3.2.0. `pip check` passed with pytest 8.3.5 installed.
Offline smoke checks verified the Torch-to-NumPy conversion, plain and
structured Groq responses with a mock HTTP transport, benchmark chunk IDs,
and import of the local Phase 4 utility. No live provider calls were made.

The clean environment passed **89 unit-runner tests**, including the six
native Chroma cases, and **33 integration tests**, with zero failures,
errors, or skips. Pytest reported two unit-runner and six integration
dependency deprecation warnings. The integration suite used disposable
PostgreSQL 16.14 and Chroma 0.5.15 with deterministic embeddings. It exercised
vector and hybrid retrieval, BM25-only hydration, optional reranking, SQL
eligibility and rollback, deletion-pending exclusion, and citation contracts.
The runner removed its PostgreSQL container after the suite.

## Native Groq provider

Replaced ChatGroq with a cached, synchronous provider over the official Groq
SDK. The provider owns request serialization and Pydantic tool parsing.
Chat and comparison services still own prompts, retry order, user-facing
fallbacks, and model attribution. LangChain Core still supplies retrieval
documents and the embedding interface. See
[ADR 005](../decisions/005-native-groq-provider.md).

The audit matched 32 ordinary mock cases and four chat orchestration cases.
The production regression tests compare exact request bodies against the
legacy plain request and all three named tool schemas. They cover malformed
JSON, missing arguments, and an invalid tool call preceding a valid one.
Typed provider errors, HTTP status, and structured codes drive quota and
timeout handling. Malformed JSON containing “quota” now takes the ordinary
parse-error path. QA can try plain text on that model. Comparison and
recommendation keep their existing parse-failure responses.

The provider explicitly retains two SDK retries and `timeout=None`. The audit
observed that omitting the timeout argument would use the Groq SDK defaults
of five seconds for connect and sixty seconds for the other HTTP phases.
Mock HTTP tests measure request order without waiting on real retry delays.
QA can make six primary HTTP attempts for an exhausted 503 or read timeout
before fallback. Comparison and recommendation stop after the SDK's three
attempts for those errors.

A clean Windows Python 3.11.18 install resolved 133 runtime distributions
from 21 direct declarations, excluding bootstrap and pytest packages.
The previous clean install resolved 134. Groq 0.37.1 is a direct dependency
and `langchain-groq` is absent. The install retained LangChain Core 0.3.86,
Chroma 0.5.15, NumPy 1.26.4, Torch 2.4.1+cpu, and Sentence Transformers 3.2.0.
Pydantic resolved to 2.9.2 and HTTPX to 0.28.1. `pip check` passed with
pytest 8.3.5 installed.

The clean environment passed **123 unit-runner tests**, including **34**
native provider cases, and **33 PostgreSQL/Chroma integration tests**.
There were zero failures, errors, or skips. The unit runner reported two
Pydantic class-based configuration deprecation warnings. Integration
reported five warnings of that type and one Starlette warning about the
deprecated AnyIO `BlockingPortal` alias. The runner used disposable
PostgreSQL 16.14 and Chroma 0.5.15 and removed its container. Offline checks
also verified client reuse, benchmark chunk IDs, and import of the local
Phase 4 utility. Verification used mock HTTP or fake providers throughout.
No live model behavior or latency comparison was measured.

## Remove LangChain Core

The retrieval service now constructs local Pydantic-backed
`RetrievedChunk` values for vector hits and BM25-only hydration.
The type validates text and metadata, copies the outer metadata dictionary,
retains mutable fields and value equality, and defaults the optional ID to
`None`. Numeric ID coercion remains available. The vector hit list and
lookup use the same chunk object. The API continues to serialize citation
dictionaries. See [ADR 006](../decisions/006-remove-langchain-core.md).

The direct query helper uses the cached SentenceTransformer and the same
one-element input batch. An offline comparison against the embedding module
exported from `774573a` used the same public MiniLM revision and cached
CPU model instance. All four 384-dimensional query vectors matched bit for
bit, including Unicode and whitespace inputs. The three-document batch
also matched exactly. A disposable cosine collection returned identical
order, canonical IDs, and raw distances. No GPU run or performance
comparison was made.

Before removing the requirement, the migrated code passed 131 unit-runner
tests and 33 PostgreSQL/Chroma integration tests. Tests cover constructor
validation, metadata copying and mutation, shared result identity, model
caching, retrieval, SQL eligibility, citation scores, and benchmark IDs.
The 34 native Groq mock-provider cases remain in the unit runner.

The requirements installed successfully in a fresh Windows Python 3.11.18
environment. The clean baseline had 21 direct and 133 total runtime
packages. The new install has 20 direct and 122 total runtime packages,
counted before installing pytest. No LangChain distribution was installed.
Removing Core's `packaging` bound changed the resolved version from 25.0
to 26.3. `pip check` reported no broken requirements with pytest 8.3.5
installed. Chroma 0.5.15, Groq 0.37.1, SentenceTransformers 3.2.0, and
CPU Torch 2.4.1 remained installed.

The clean install passed all 131 unit tests and all 33 integration tests
with zero failures or skips. The integration runner used disposable
PostgreSQL 16.14 and temporary Chroma 0.5.15 storage, then removed the
container. The unit run logged two Pydantic configuration deprecations.
The integration run logged five of those and one Starlette/AnyIO
`BlockingPortal` deprecation. Groq tests used mocked responses.

The untracked Phase 4 utility remains unchanged. Its Core import on line 47
and its type checks on lines 248 and 454 need a future local update to
`app.core.retrieved_chunk.RetrievedChunk`. A clean-environment import check
confirmed that the utility raises `ModuleNotFoundError` for `langchain_core`.
The tracked benchmark imported and returned the same canonical ID from a
retrieval result and a citation mapping.

## Offline answer-quality evaluation foundation

Added [an offline review protocol](../answer-evaluation.md) and a validator for
private saved answers, their exact prompt evidence, and the citation cards
returned to the user. The validator summarizes reviewer judgments across five
dimensions and leaves missing judgments pending. Structural validity allows
recording incorrect source references and unsupported answers for review.

Tests verify that Q&A cards come from eligible evidence supplied to the
provider, retain the SQL filename and physical PDF page, and display an
excerpt from the corresponding passage. A synthetic PDF with a blank first
page exercises ingestion, retrieval, the chat API, and saved history.
Empty or below-threshold evidence triggers refusal without generation.
Provider exhaustion surfaces the Q&A error state even when retrieved cards
remain visible. A mocked unsupported claim and inline reference still pass
through beside a valid card. These tests establish provenance and error
behavior. Human review is needed to judge claim support.

Python 3.11.18 and pytest 8.3.5 passed all 195 unit tests and all 46
PostgreSQL/Chroma integration tests with zero failures or skips. The runner
used disposable PostgreSQL 16.14, temporary Chroma storage, deterministic
embeddings, and mocked provider responses. It removed the PostgreSQL
container. The runs reported existing Pydantic and Starlette/AnyIO
deprecations. No live Groq responses or answer-quality scores were collected.

## Neutral message when answer generation fails

Local chat showed a daily-quota message after the provider rejected the
configured credential with HTTP 401. The fallback chain used the same message
for every exhausted attempt, regardless of the provider error. The response
now reports that the AI service is temporarily unavailable and asks the user
to try again later. The fallback sequence, error status, retrieval behavior,
and citation suppression are unchanged.

The offline unit suite passed 195 tests with two Pydantic deprecation warnings.
The regression test covers mocked HTTP 401 and 429 failures, checks the neutral
wording, and verifies that failed answers return and save zero citation cards.

A running application container without auto-reload must be restarted or
recreated to load updated Python code, even when the source is bind-mounted.
Recreate the app container if its Compose environment has changed. No
container was restarted or recreated during this change.

## UI redesign foundation and application shell

Kept React, Vite, React Router, React Markdown, and plain CSS. Added semantic
light and dark tokens and a local appearance preference that follows the OS by
default. Existing screens now share a persistent protected layout with desktop
sidebar collapse, native mobile navigation, breadcrumbs, and a skip link.
The existing two-pane chat adapts to narrow widths while the sources-panel
redesign remains deferred. See the [UI design guide](../ui-design.md) for the
tokens, component conventions, and API-dependent features.

The PATH shims reported errors, so verification used the existing Node
24.14.0 and npm 11.9.0 executables directly. Vite 5.4.21 built the frontend
in an isolated copy without local environment files. Headless Chrome used a
synthetic loopback API with external requests blocked. It passed auth redirect,
sign-in and sign-out, protected routes, sidebar persistence, theme persistence
and system changes, chat history and reply rendering, and mobile keyboard
dismissal with focus restoration. The layout was checked at 320, 390, 768,
900, and 1440 CSS pixels, and synthetic screenshots were saved locally.
The light sidebar label measured 5.14:1 against its background. No packages
were installed and no application server or persistent data was used.

## Authentication experience

Login and signup now share a split editorial layout on desktop and a compact
single-column layout below 56 rem. The screens reuse the InCite brand,
appearance selector, and semantic tokens. Native form controls preserve
autofill hints. Inline validation, a keyboard-accessible password toggle,
and a synchronous in-flight guard handle common form states.

The fetch client now redirects on 401 only when the request sent a Bearer
token. Invalid credentials remain visible on the login form. The registration
and login API contracts, token storage, and expired-session behavior remain
as before.

Vite 5.4.21 built an isolated copy using Node 24.14.0 and npm 11.9.0. Headless
Chrome passed mocked login and signup successes and failures, duplicate-submit
checks for both modes, field validation, password toggle and keyboard order,
expired-session redirect, theme persistence and system changes, and 320 px
and 390 px layouts. Five screenshots used synthetic data. No backend files,
dependencies, or persistent application data were changed.

## Research library dashboard

Replaced the basic collection grid with a responsive library showing real
collection counts and creation dates. Added local name search, four sort
orders, and separate loading, empty, error, and no-match states. Cards are
links with an independent keyboard-accessible action disclosure.

The protected shell owns the collection list. The dashboard and both sidebars
read it, and confirmed mutations update it locally. Native create and delete
dialogs validate input, prevent duplicate submits, display API errors, and
restore focus. A 202 deletion hides the collection and reports pending cleanup
while preserving existing chats.

The isolated Vite production build passed. Headless Chrome with a synthetic
loopback API and external requests blocked passed list loading and retry,
navigation without a second list fetch, search and sorting, creation and
deletion success and failure, cancellation, keyboard focus, theme switching,
and layouts at 320, 390, 768, and 1440 px. Six screenshots were captured.
No backend code, dependency declarations, or real collections changed.

The final review reserved two lines for card titles and kept the full name
on the link for assistive technology. The desktop heading uses 44–48 px at
the default root size and retains its earlier mobile sizing. Sidebar
shortcuts sort a copy of the collection list newest first. The production
build and mocked browser suite passed again. The checks verified that a
long title kept the same row height, exposed its full accessible name,
and fit at 320, 390, 768, and 1440 px. Changing the dashboard sort did
not change sidebar ordering.


## Collection detail and PDF upload redesign

Redesigned the collection detail page inside the existing shell. The page
shows real document counts, status and available page counts, filename search,
and a link to the existing chat route. Long filenames wrap on narrow screens.
Drag and drop and the file picker share one upload path. Client-side checks
catch an obvious non-PDF or multiple files. File contents and configured size
and page limits remain enforced by the API.

Status polling uses one collection list request at a time while PDFs are
processing. Refresh errors leave the last known statuses visible for retry.
Leaving the collection aborts the page's requests and clears its timer. Native
deletion confirmation displays API errors inline and keeps the row on failure.
An accepted deletion removes the row and reports pending cleanup.

The isolated Vite production build passed. Headless Chrome with a synthetic
loopback API verified both upload inputs, invalid input and server rejections,
duplicate submission protection, processing-to-ready updates, polling retry and
cancellation on navigation, deletion cancellation and failure, accepted
asynchronous deletion, filename search, long filenames, themes, and layouts at
320, 390, 768, and 1440 px. Six screenshots were captured. The browser run used
mocked ingestion and deletion responses, so it did not verify real server
processing or physical cleanup.

The final visual review limits filenames to two lines with an ellipsis,
including unbroken names. The full name stays available to assistive
technology, on hover and keyboard focus, and in deletion confirmation.
Workspace navigation remains available with no ready documents. Upload guidance
calls 20 MB the default and leaves enforcement to the configured server limit.
The production build and mocked browser suite passed again. The checks covered
the filename clamp and status/action separation at 320, 390, 768, and 1440 px,
tooltip dismissal, the full accessible filename, and the empty collection's
workspace link. The browser environment used synthetic data.

## Three-panel research workspace

The chat route uses the full viewport within the protected layout. Its own
navigation replaces the regular collection sidebar. It keeps the library,
document management, account controls, and theme within reach. Desktop side
panels collapse independently. Below 72 rem, native modal drawers leave the
conversation and composer in view until needed. The document list refreshes
while processing is active. With no ready PDFs, chat history remains readable
and the composer points to document management.

Chat sends, including follow-up suggestions, share a single submission path.
Switching conversations cancels stale history requests. The workspace shows
Markdown, comparison sections, recommendations, and stored citation arrays
through the existing API. Sources are selected per assistant reply and show
the reported filename, physical page, and excerpt. New responses marked as
provider failures supply no new source cards. Historical messages lack the live
provider status, so the UI preserves their stored citation arrays. Retrieval
scores are omitted. An interrupted network send restores the draft without
replaying it automatically.

The isolated Vite production build and the localhost mocked Chrome suite
passed. The browser suite covered new and saved chats, rapid history
switching, duplicate submissions, source association across replies,
provider and network failures, document readiness, Markdown and follow-ups,
panel tools, Escape, focus restoration, and light, dark, and system themes.
Layouts were verified at 320, 390, 768, and 1440 px. Six synthetic screenshots
were captured. The run did not exercise live Groq, persistent user data,
native handset keyboards, or screen readers.


The visual refinement uses numbered source disclosures with filenames limited
to two lines when collapsed. The full name is available through assistive
technology, native hover text, keyboard focus, and expanded cards. Physical
page labels stay with their excerpts. A new provider failure selects its own
no-sources state, while earlier source-bearing replies remain selectable.

Assistant replies now use a divider instead of a card, and user messages keep
their bubbles. Standard standalone Markdown pipe tables use the existing
renderer with a small workspace-only parser. Wider tables and fenced code
scroll inside the reply. A unified composer uses a labeled send arrow and a
pending indicator while retaining the existing send guard.

The isolated production build and mocked Chrome checks verified the refinements
at 320, 390, 768, and 1440 px. The checks covered long source names, keyboard
focus, disclosures, Markdown and containment, pending sends, source selection
after provider failure, themes, and responsive drawers. The checks used
synthetic API responses and browser emulation. Native handset keyboards and
screen-reader interaction were outside the test scope.

## UI redesign release verification

At workspace commit `196abaa`, headless Chrome used the production frontend
and actual FastAPI routes on loopback. The test used PostgreSQL 16.14 in a
disposable container, temporary embedded Chroma 0.5.15 and uploads, a
synthetic account, and a two-page synthetic PDF. PyMuPDF extracted text,
PostgreSQL stored the chunks, and an existing offline MiniLM snapshot
generated 384-dimensional embeddings in Chroma. Hybrid retrieval reached a
deterministic mock at the backend LLM boundary. The browser showed the
correct filename, physical page 2, and retrieved excerpt. No model download
or live provider request occurred.

The journey covered signup, logout, login, session and theme persistence,
collection creation, status updates from processing to ready, saved chats
and sources after refresh, and mobile drawers. It verified that the pending
deletion excluded the document from retrieval while its file and vectors were
still present. The actual worker then removed the PDF, SQL chunks, and vectors.
Collection deletion updated the dashboard and sidebar and completed cleanup.
The disposable PostgreSQL container was removed after verification.

The existing backend suites passed **195 unit tests and 47 PostgreSQL/Chroma
integration tests**, with zero failures or skips. These suites use synthetic
fixtures and deterministic embeddings where configured. The separate browser
journey used actual MiniLM embeddings. The production build and
`git diff --check` passed. Chroma logged a non-blocking PostHog compatibility
warning because the installed `capture()` signature rejected the positional
arguments from Chroma's telemetry adapter. The test's outbound HTTP guard
remained active. Native mobile keyboards, screen-reader interaction, and live
provider behavior remain outside this verification.

The README screenshots were captured separately from the built UI using
fictional research fixtures and a loopback demo API. The gallery contains
five lossless WebP assets and leaves private evaluation material outside Git.

## Workspace usability refinements

Kept the existing UI branch after checking GitHub's main and redesign refs.
Moved the authenticated theme control into the headers. The button switches
between light and dark in one action, and a small disclosure retains Follow
system. The existing preference storage and pre-paint theme update also serve
the login selector.

Chat deletion now uses the shared confirmation dialog. It shows the chat
title, prevents repeat requests, and keeps failures in the dialog without
removing the chat. Focus returns to the original button on dismissal or to
New chat after successful deletion removes that button. The frontend scan
found no other browser alert, confirmation, or prompt calls.

Desktop navigation and sources use independently resizable separators.
Width preferences are local, and resizing keeps chat state and the draft
intact. The conversation stays at least 500 px wide in the desktop layout.
Either panel can collapse with its header icon and reopen at the saved width.
The expanded reading area gives tables, code, and the composer more space.
User bubbles fit short messages and retain wrapping and an accessible author
label. Tablet and mobile panels still use drawers.

The isolated Vite production build and mocked Chrome checks passed at 320,
390, 768, 1024, and 1440 px, with an additional width-limit check at the
1152 px desktop breakpoint. The checks covered theme persistence, chat
deletion success and failure, focus and Escape, keyboard and pointer
resizing, width persistence, Markdown, mobile drawers, and draft and
request stability. Eight synthetic screenshots were saved outside Git for
visual review. This pass used mocked responses and no live Groq requests.

## Shared appearance, account footer, and sidebar scrolling

Login and signup now use the same theme control as authenticated pages.
Password visibility uses the shared icon button. Both sidebars use a compact
account footer with initials derived from the email identifier, full identity
text, and an accessible logout icon. The Library and Workspace labels describe
the same routes and workflows in broader terms. Account names remain a
separate profile milestone.

Collection shortcuts use the available sidebar height above the account
footer. The workspace uses a single navigation scroll region for chats and
documents. Both regions and the conversation and sources panels use thin,
theme-aware native scrollbars. Desktop visibility is saved alongside widths.
Drawer close events are scoped to the drawer that fired them so rapid switching
from navigation to sources leaves the newly opened drawer available.

The isolated production build and two mocked Chrome suites passed at 320,
390, 768, 1024, and 1440 px. The checks covered login and signup, all theme
modes, logout and refresh persistence, keyboard password visibility, long
account identities, pinned footers with 36 collections and 33 chats and PDFs,
and desktop panel and mobile drawer controls. Seven synthetic screenshots
were saved outside Git. This pass used mocked API responses. Physical-device,
screen-reader, and live-provider testing were outside its scope.

The release gallery was regenerated from the final usability build using a
fictional coastal-research collection and a synthetic account. The five
lossless WebP images show the light and dark Workspace, the Library, document
management, and the mobile Workspace. The gallery uses mocked API responses.
The integrated FastAPI and ingestion results above describe the earlier
browser journey. The final UI changes were checked separately in Chrome.

## Account settings and password session revocation

Registration now validates and stores a full name. The shared account
control opens Profile or Security settings in the library and workspace.
Existing accounts display their email until a name is saved. Successful edits
update the shared authentication state and persist in PostgreSQL.

Alembic revision `e5f6a7b8c9d0` adds nullable `users.full_name` and non-null
`users.auth_version` with a database default of 0. Apply the migration
using the documented deployment sequence before starting the updated app.
The migration preserves account IDs, existing passwords, and ownership.

Password changes verify the current bcrypt hash, enforce the 72-byte limit
for the replacement, and compare the observed session version in the same
SQL statement that writes the new hash and increments the version. This
avoids holding a row lock through bcrypt while ensuring a stale change
cannot overwrite a winning update. Signed tokens without a version still
work for version-0 accounts. Invalidated tokens fail their next protected
request. Request validation omits submitted values from auth errors, and
database exceptions hide bound parameters.

Verification passed with 211 unit tests and 51 integration tests against
disposable PostgreSQL 16 and Chroma, with zero failures or skips. The
integration suite tested migration of a populated schema, authorization,
password validation, concurrent changes, and legacy token revocation.
The production build and mocked Chrome account workflow passed, including
mobile drawers at 320 and 390 px, keyboard focus restoration, and immediate
profile updates. Browser checks used synthetic accounts and mocked HTTP.
Groq and persistent application data were outside the test scope.

Local rollout verification followed the disposable tests. The PostgreSQL
backup was nonempty, and `pg_restore --list` confirmed a readable archive
catalog with the expected tables. Account, collection, document, chat-session,
and message counts matched before and after the upgrade to `e5f6a7b8c9d0`.
Only the app container was recreated. The original database container and
the PostgreSQL, upload, and Chroma mounts were retained. The health check and
both new routes were verified against the running app. A manual check confirmed
that saving a profile name worked through Account settings.

## Standalone conversational messages

A fixed whole-message allowlist handles greetings, thanks, farewells, and
questions about InCite's document features after the existing authorization
checks. This avoids running retrieval or generation for these requests.
Both turns are saved without a retrieval log. The workspace uses
`is_conversational` to keep the earlier sources selected for these replies.
Failed and citation-free research responses keep their existing behavior.

For research requests, prompt history now keeps up to three substantive user
turns from the latest 30 previous user messages. Conversational turns and
assistant replies are still visible in chat history. Document questions,
mixed greetings and document requests, and contextual follow-ups still
use fresh eligible evidence.

Verification passed with 97 focused unit tests and 18 integration tests
against disposable PostgreSQL and Chroma. The integration run used mocked
providers. The production frontend build and mocked Chrome checks passed
for source selection, a failed reply, and a workspace without a ready PDF.

## Research reply presentation

The generic Answer heading came from the model's Markdown. The QA prompt
now asks for a direct opening, and the workspace suppresses only an
isolated, generic opening label when rendering an answer. This also handles
saved answers without editing the transcript. Descriptive headings and
structured comparison sections still render. Assistant authorship remains
available through each reply's accessible name.

The attribution paragraph came through the separate reasoning response
field, including a fallback derived from citation metadata. For successful
answers, the workspace presents that provenance through the source-count
button and Sources panel. The API field and citation metadata are retained.

Explore further rows fill and focus the composer. An existing draft remains
in place unless the user chooses to replace it. Sending still uses the
normal composer action.

Follow-up formatting now makes the structured field optional and separate
from answer Markdown. A clearly labeled trailing numbered question list
can be recovered when a structured QA response reports sufficient evidence.
Malformed suggestion fields leave the answer usable. Plain-text fallbacks
and insufficient-evidence responses offer no suggestions. The server removes
exact repeats of the current question and questions in its 30-message
lookback. The normalizer leaves ambiguous Markdown and existing stored
transcripts intact. Suggestions are returned with the live chat response
and are not persisted or restored when history reloads. The model's
reported evidence status controls suggestions and does not verify claims.

The presentation pass ran 60 focused backend tests and mocked browser
checks for the source panel, Markdown, and draft protection. Structured
follow-up verification passed with 107 focused unit tests and 15
disposable PostgreSQL/Chroma integration tests, including three successive
research questions. Mocked Chrome checks covered saved messages, keyboard
activation, draft protection, and mobile layouts. The production build
and whitespace checks passed.

### Casual greetings and session restoration

The conversational allowlist now accepts casual greetings and complete
combinations of recognized phrases. A recognized opening with unrecognized
text still takes the research path. The same matcher filters prompt history.

Each collection workspace uses a `session` query parameter for its selected
chat. The client checks the existing authorized session list for collection
membership before loading messages. New chat uses a URL without a session
parameter. A successful first reply adds the session ID and keeps the
in-memory reply, avoiding a second history request. A refresh loads the saved
messages and citations for that session. Drafts and current-turn suggestions
remain in memory.

The browser regression uses a synthetic API. Build the frontend with
`VITE_API_BASE_URL=/api`, then run `node tests/workspace-session.mjs` from
the frontend directory with Node's WebSocket support and local Chrome.

### Structured responses and citation eligibility

Manual testing surfaced two independent gaps. The provider adapter expected
tool calls and could pass a JSON response envelope through the plain-text
fallback. Chat then attached excerpts whenever a model returned text,
including a clarification or a response that explicitly reported insufficient
evidence.

The adapter now validates complete response envelopes from tool arguments
or message content, including a standalone JSON fence. Invalid or ambiguous
envelopes use the existing fallback chain. If the chain produces no usable
answer, the workspace receives the neutral failure message. Answer Markdown
inside a validated envelope is kept as content, including JSON examples.

Before returning or saving new QA replies, chat publishes citations only
when validated output explicitly reports a supported answer and eligible
evidence was supplied. Clarifications, unverified plain prose, and
insufficient-evidence replies clear citations, suggestions, attribution, and
retrieval confidence. Provider failures retain the existing error status.
Comparisons and recommendations keep their existing sections and cards.
The internal retrieval log retains the retrieved chunk IDs and scores even
when the reply exposes no citations. The support flag helps govern
presentation and does not verify individual claims. Historical rows were
left intact.

Standalone variants such as `yo`, `how r u`, and `wassup` now use the local
conversational router. Mixed messages still require a full phrase match to
bypass retrieval.

Verification passed with 157 focused unit tests, 26 disposable PostgreSQL
and Chroma integration tests, the production build, the mocked Chrome chat
restoration test, and the whitespace check. Mocked provider cases covered
bare and fenced JSON, malformed envelopes, and plain-text clarification.
The integration tests verified both the API and the saved transcript for
supported and unsupported replies. No live provider calls were used.

Final manual review confirmed standalone conversational replies,
insufficient-evidence handling, and normal research responses. A chat can
be restored from its URL once the first response returns its session ID.
Supported Q&A replies can still show all eligible passages sent to the
model. Selecting passages that support specific claims remains separate work.

## Model-selected Q&A citation attribution

Previously, a supported Q&A answer could display every eligible prompt passage,
even if some passages were unrelated to the answer. The Q&A prompt now labels the
filtered passages once for the entire request, and the same lookup validates the
structured selection from the provider. Valid selections are deduplicated by
canonical chunk in model order. Cards use only backend metadata, with distinct
chunks on the same physical page kept separate. Malformed or missing selections
do not discard usable answer text or trigger another provider call.

Full retrieval diagnostics remain in query logs. A separate debug trace for Q&A
records the canonical mapping and selection outcomes without recording source
text. The offline review tool accepts this trace as optional metadata. Live
answers with no valid attribution display a neutral notice. History restores the
validated card subset from existing storage, while the notice is live-only.
Historical messages keep their saved cards, and comparison and recommendation
keep their existing behavior and public formats. Source IDs establish prompt
membership, and reviewers still assess whether the cited evidence supports the
answer's claims.

The focused offline suite passed 188 unit tests with two existing Pydantic
deprecation warnings. The production frontend build and mocked Chrome workspace
test verified the live notice and citation restoration. The new disposable
PostgreSQL and Chroma cases verified subset persistence, missing attribution,
and independent retrieval diagnostics. The earlier full run exposed one
follow-up fixture that still expected all retrieved passages as cards. After
the fixture was corrected, the full disposable suite passed all 69 cases
without failures or skips. It reported five existing Pydantic and AnyIO
deprecation warnings. Provider traffic was mocked throughout.

During a manual smoke test with the running Groq model, the user asked two
supported Bitcoin questions. Five passages were retrieved for each question.
The replies displayed three and two source cards, respectively. This confirms
that the running application can display a selected subset. The smoke test did
not measure citation precision or completeness or independently verify the
answer claims.

## Paired citation-quality pilot

The eleven-case pilot compared all eligible prompt passages with the
model-selected subset using one saved answer per case, a common support
gate, and the same excerpt formatter. Eight original attempts hit the
provider's tokens-per-minute limit. All eight succeeded in a separately
authorized continuation with at least 65 seconds between requests and
separate attempt journals. All judgments are AI-assisted and provisional.
Zero cases have been human-reviewed.

Selection reduced the cards from 40 to 16 and increased displayed-excerpt
precision from 40% to 68.8%. Mean per-case excerpt completeness dropped
5.93 percentage points, exceeding the five-point tolerance. Both policies
retained 6/6 essential claims in their full chunks and displayed excerpts
that covered only 2/6. Some supporting chunks were never selected. One
partially answerable response contained grounded claims, but its support
flag withheld citations in both arms. Evidence selection and excerpt
fidelity do not establish factual accuracy.

One approved book excerpt contained published sample recovery codes that
the initial screen missed. The source-sharing review should inspect example
tables as well as identifiers and credential-shaped strings. No sample
values or private captures are published here. The paired protocol and
denominators are in the [answer-evaluation guide](answer-evaluation.md#paired-citation-quality-pilot).

### Offline excerpt selection

The existing question-overlap formatter can prefer topic words to the
answer's supporting details. The offline answer-aware variant added
answer-word overlap and an optional adjacent sentence within a fixed
length budget. It changed nine of 16 excerpts while preserving the
selected source IDs, metadata, and full-chunk judgments.

Provisional excerpt precision improved from 68.8% to 87.5%, and completeness
rose by one claim out of 41. Essential excerpt coverage fell from 2/6 to
1/6, so retain the current formatter. The fixed-source comparison did
not address unselected supporting passages, the support gate for
partially answerable replies, or factual accuracy. No live calls or
production changes were made. See the [excerpt comparison protocol](answer-evaluation.md#fixed-source-excerpt-comparison)
for the setup and local timing results.

## Retrieval depth sensitivity

Retain K=5 as the hybrid Q&A default. The offline sweep used 18 pilot and
12 held-out questions at depths 3, 5, 10, and 15. Eight timed repetitions
per question and depth yielded 960 timed retrievals after 120 warm-ups.
The run reused the archived corpus and MiniLM model with a disposable
Chroma clone and read-only SQL eligibility checks.

K=3 lost five known fully relevant pilot passages and two held-out
passages relative to K=5. K=10 and K=15 gained four and five on the pilot.
Each gained one and lost one on the holdout. The deeper settings increased
the observed p95 and raised mean estimated context tokens to about 1.9
and 2.9 times. Their wider vector and BM25 candidate pools also changed
RRF order within the first five. The 0.05 filter removed zero passages,
and Q&A has no separate local context-token cap.

All judgments remain AI-assisted and provisional, with zero
human-reviewed questions. The deeper ranks contain many unjudged
passages. Historical K=5 order only partially reproduced, and MiniLM token
estimates apply to the source block without measuring provider tokens.
The sweep supports keeping the current default for this workload and
does not establish generated answer quality improvements. See the
[retrieval evaluation guide](../retrieval-evaluation.md#retrieval-depth-sensitivity)
for the separate result sets, methodology, and limitations.


## Production observability and error handling

The earlier daily-quota message treated every exhausted provider chain as quota
exhaustion, including authentication failures. The neutral user-facing message
remains. Internal diagnostics now record fixed categories for authentication,
rate limits, timeout, connection, upstream errors, invalid output and other
provider failures. The application owns fallback decisions and disables SDK
retries. The shared defaults are four sends, 5 seconds for connection, up to
30 seconds for one attempt and 45 seconds for the generation chain. Permanent
credentials and configuration failures stop immediately. Provider credential
errors never invalidate an InCite session.

Request IDs correlate safe HTTP completion, retrieval and generation events.
Worker attempt IDs correlate cleanup and ingestion outcomes without exposing
filenames or source content. Removed generated recommendation dumps and raw
datastore exceptions from public health checks. The retrieval benchmark
consumes structured mode diagnostics instead of parsing stdout. No retrieval
or citation benchmark was rerun.

PostgreSQL eligibility failures still fail closed. A store outage before
persistence returns 503, while a genuine evidence miss returns the existing
refusal. Provider failures intentionally saved to chat history retain HTTP
200 with the failure marker, including comparisons and recommendations.
Query diagnostics run in a best-effort transaction after chat persistence and
reuse the request's database session. If the diagnostic write fails, the
response can use the persisted session ID without another database read. The request reference is displayed
live only, and ambiguous save failures direct users to check history before
resending.

This change requires no schema migration or monitoring service. Readiness
does not probe Groq or validate Chroma index contents, and provider timeout
cancellation cannot establish whether an in-flight request was processed.

Verification covered 347 unit cases and 73 disposable PostgreSQL and Chroma
integration cases across the initial runs and focused reruns. The focused
reruns corrected references to the replaced provider helper and outage
assertions that assumed empty fixture history. Provider HTTP was mocked.
The Vite production build and mocked Chrome workspace checks passed, including
session preservation during provider failure, request references, redacted
errors and draft recovery. The Python runs reported existing Pydantic and
Starlette/AnyIO deprecation warnings.

The pre-commit review separated provider waiting from event-loop and resolver
shutdown, redacted malformed database configuration errors at startup, and
distinguished a missing index for ready documents from an empty collection.
An integration regression forces a PostgreSQL error during the optional
diagnostic insert and verifies that the already-saved answer and citations
still reach the client. The review reran the affected provider, privacy,
eligibility, and persistence tests using mocked HTTP and disposable stores.

## Docker isolation and offline MiniLM

The earlier local image contained about 221 MB of uploads and 24 MB of
Git metadata. The candidate uses a default-deny build context and explicit
copies of backend source and Alembic files. A dependency stage prepares the
virtual environment from the existing requirements. The Linux amd64 runtime
passed native PostgreSQL-driver imports, synthetic PDF extraction and Chroma
search with CPU-only PyTorch and without a compiler or PostgreSQL headers.
The BuildKit context audit found 69 allowed files, including build inputs.
The exported candidate's nine layers contained 66 reviewed application
files, with no private artifacts or credential-pattern matches in the
application files. Compose no longer overlays the image with the repository
checkout. The running app and its persistent storage were left in place for review.

The public MiniLM snapshot is pinned at
`1110a243fdf4706b3f48f1d95db1a4f5529b4d41`. Provisioning verifies every
allowlisted file and installs the snapshot atomically in an external model
volume. Docker mounts that volume read-only and validates the snapshot
before serving requests. Model initialization remains lazy. A lock
prevents duplicate cold loads and leaves initialization retryable after
failure. Startup failures now pass through the ASGI lifespan path so a
missing snapshot stops the API cleanly. The default hybrid configuration
leaves reranker weights unloaded.

The candidate was tested with networking disabled. The same provisioned
snapshot was reused across container lifetimes. Three synthetic inputs
produced identical 384-dimensional vectors in the existing image and the
candidate. This checks the exercised inputs and runtime, without rescoring
the existing corpus. The candidate passed all three health routes with
disposable SQLite and Chroma. Separate PostgreSQL/Chroma integration tests
covered the affected application paths.

Measurements used the same definitions as the earlier local probe, with
two fresh processes, a 1,200-vector synthetic index, and six warm calls.
Docker's image-inspect size decreased from 871 MB to 539 MB. The model
volume holds about 92 MB outside the image. Docker history reported the
dependency layer at 1.89 GB before and the runtime virtual-environment
layer at 1.84 GB after. These layer figures and the image-inspect size are
different storage metrics.

- Time to the disposable API's first healthy response was 24.9 s before
  and 21.7 s in the candidate. Snapshot verification separately measured
  3.27 to 3.32 s on the read-only test bind mount and occurs before readiness.
- Cached first vector calls took 2.83 to 3.76 s before and 2.27 to 2.54 s
  in the candidate, measured after startup. Warm calls took 43 to 66 ms
  before and 45 to 82 ms after, with medians of 53 and 54 ms.
- Idle process RSS was 466 MiB before and 477 MiB after. RSS after the
  first vector call was 543 to 544 MiB before and about 558 MiB after.
  These process values differ from the earlier running-container working
  set reported by Docker stats.

The small timing samples reflect the local VM, image and mount layouts.
They do not establish a warm-query or startup speedup for production.
Plan around one backend worker and treat 1 GiB of memory as an initial
hosting estimate until production-sized indexing and concurrency are
measured. Production startup needs the provisioned model volume. The
offline guarantee covers the pinned MiniLM snapshot.

Verification included 66 distinct focused unit cases and 10 disposable
PostgreSQL/Chroma integration cases. The initial startup regression
identified the lifespan error-handling issue, and the focused rerun
passed. No live provider requests or retrieval-quality experiments were
run.


The final deployment review reused the nine-layer audit and matched all 66
candidate runtime files to the pending source. A fresh disposable external
model volume accepted the verified public snapshot with networking disabled.
Provisioning recovered from a simulated interrupted staging directory, and a
second invocation verified the installed snapshot without a download. The
candidate then ran the packaged Alembic chain to `e5f6a7b8c9d0` on disposable
PostgreSQL 16 and returned HTTP 200 from all three health endpoints with
disposable Chroma and the model volume mounted read-only. The live database
was already at that revision. The reviewed Compose configuration matched the
existing PostgreSQL, Chroma, and upload mounts. The controlled Hub download
path remains mocked.

### Local deployment recovery preparation

The local rollback image packages the previous stable revision
`fdfe742fbb6efc0dadfc2b1da6acec6714de02fb` from an isolated, allowlisted
build context. Unchanged Python requirements let it reuse the candidate's nine
audited layers. The added layers and merged application filesystem passed
inspection. With disposable PostgreSQL and Chroma, the rollback image reached
the existing Alembic head, returned HTTP 200 on all three health endpoints, and
loaded the pinned MiniLM snapshot offline for a synthetic embedding. Its
Compose override preserves the existing data mounts and configures the legacy
loader to use the verified snapshot.

For the coordinated backup, the app stopped gracefully and the PostgreSQL
server stayed online. There were no remaining application database connections,
in-progress ingestions, or pending deletions. Each archive was checked against
the quiesced store. A host SQLite check of the first Chroma archive reported a
full-text index warning, so the original app was restarted before any
replacement. The host used SQLite 3.53.1. The archived data was then tested
using the candidate's bundled SQLite 3.46.1 and Chroma. The SQLite and full-text integrity checks passed, and the
restored Chroma client could enumerate and count records in all collections.
This verifies recovery in the deployment runtime. Compatibility with the host
SQLite version remains unverified.

A fresh three-store backup passed verification before the candidate rollout.
The PostgreSQL archive catalog was readable and a disposable restore matched
the live revision and row counts. All 63 upload files and 77 Chroma files
matched the archived checksums. The full Chroma archive reopened in the
candidate runtime, where SQLite and FTS integrity checks passed. The backup
and its checksum manifest remain private.

Only the application container was recreated with the audited candidate.
PostgreSQL stayed on the same container and Alembic revision
`e5f6a7b8c9d0`. Record counts, persistent mounts, and upload and Chroma
file checksums were unchanged. The 11-file pinned MiniLM snapshot passed
verification on a read-only mount. All three health routes returned HTTP 200
with request IDs that matched structured completion events. The OpenAPI
contract and local frontend CORS behavior were unchanged. Hybrid retrieval,
Top-K 5, and one Uvicorn worker remained configured. The clean rollback image
was retained locally. The local rollout was accepted after these checks.
Automated rollout verification exercised health and API compatibility. No
separate manual generation smoke-test result was recorded.

## Persistent collection and chat names

Added authenticated PATCH endpoints for collection names and chat titles.
Requests accept only the corresponding field, trim whitespace, and reject
blank or overlong values. Collection names keep their 200-character limit and
duplicate-name behavior. Chat titles allow 120 characters. The collection
service uses the owned-active row lock to serialize a rename with logical
deletion. The chat repository uses a single `UPDATE` scoped to the session ID
and owner. Archived chats remain accessible to their owner and retain their
messages and citations. Automatic titles are assigned at session creation.

The frontend reuses the library action menu and modal patterns for both
resources. On success the library or chat state replaces the returned record by
ID. Collection search, sort, and shortcut labels derive from that shared
state. Chat title changes leave the active session URL and conversation state
in place. An API failure leaves the saved label in place and the dialog open.

Keep display metadata independent of storage keys. InCite updates
`collections.name` through `lock_owned_active_collection` and updates
`chat_sessions.title` through an owner-scoped statement. UUIDs continue to
identify collection directories, Chroma collections, and chat routes. That
separation avoids a migration, file moves, and reindexing for a rename.

The frontend production build passed. A synthetic API used by headless Edge
verified the light desktop library and the dark workspace at a 390 px browser
viewport. Checks covered keyboard menus, Enter and Escape, focus restoration,
validation and API errors, duplicate submission protection, search and sort,
sidebar updates, and both labels after refresh. Chat refresh kept the selected
URL, saved messages, and citation cards. Physical devices and screen readers
were outside this check.

Eight focused tests passed on disposable PostgreSQL 16 and Chroma, with 72
tests deselected. They covered both PATCH contracts, authentication, foreign
and missing IDs, validation, deletion winning a concurrent rename, archived
history, and chat titles surviving a subsequent research answer from a mocked
provider. The collection test also checked upload paths, Chroma IDs and
embeddings before and after renaming. Existing Starlette and Pydantic
deprecation warnings were non-blocking. No live generation was exercised.

## Private PDF viewing and citation page navigation

Added authenticated PDF delivery to ready documents. The document UUID selects
the file through its active, owned collection. The endpoint returns the full
original PDF with private, no-store headers. The storage service checks that the
database path stays within the owner's collection directory, then verifies an
open handle before any file bytes are sent. The API coordinates open with
logical deletion and cleanup, then releases its locks before network transfer.
Deletion prevents new reads. In-flight authorized streams may finish, and
previously delivered bytes cannot be recalled.

New selected citation cards carry a document UUID from backend retrieval
metadata. The API and saved citation JSON use the same optional field, so
legacy records keep their excerpts without a backfill. A citation page is the
original one-based physical page, even when earlier pages yielded no text.
Clicking a citation verifies access to the document again. Page navigation tests
verify the destination and leave semantic evidence review separate.

The document library uses the shared viewer in a dialog. The workspace uses it
inside Sources so the reply and draft stay in place. The viewer fetches binary
data with the existing Bearer token, cancels stale loads, and revokes Blob URLs
when its selection or lifetime ends. Repeated jumps within the same document
reuse the bytes while reinitializing the native frame for the selected page.

Windows Chrome and Edge displayed the actual synthetic pages in the built
workspace. Pixel checks confirmed physical pages 2, 3, and 2 again after a blank
first page, plus the distinct PDF for a second document with the same filename.
The browser tests used a loopback mock API and real PDF bytes. They also checked
the 390 px sources drawer, download fallback, expired authentication, saved
excerpts after deletion, draft preservation, cancellation, and Blob URL
cleanup. Native mobile browsers and other desktop viewers remain unverified for
exact jumps. Those viewers get manual page guidance and a download action. If
consistent exact navigation is needed there, a bounded single-page PyMuPDF
render is a possible fallback. It would need explicit page, pixel, and worker
limits for untrusted files. No rendering dependency or database migration was
needed for this checkpoint.

Verification passed 34 focused unit tests and 15 focused integration tests on
disposable PostgreSQL 16 and Chroma. Integration coverage included both orders
of the deletion race. An offline Linux container check also verified that the
opened descriptor keeps reading the original bytes after unlink and replacement.
The frontend production build and `git diff --check` passed. The running app
and database containers stayed in place.

## Combined Release 2 local rollout

Commit `e464f6b` shipped authenticated PDF delivery and citation navigation alongside the previously committed collection and chat rename endpoints. The local backend image `incite:release2-candidate` had image ID `sha256:c64d7f0a4c1a0672a851e0c229037fcf97a96928d930382620012a5600e0db1e`. Six filesystem layers matched the audited predecessor. The three new layers and the final application directory matched the 66 allowlisted runtime files from the commit, accounting for checkout line endings. The frontend remains a separate build.

On an isolated network, the packaged application applied the existing migration chain to disposable PostgreSQL 16, opened temporary Chroma storage, loaded the pinned MiniLM snapshot offline and produced a 384-dimensional embedding. Synthetic authenticated requests exercised both rename operations and exact PDF delivery. A historical citation restored with a null document UUID.

During the maintenance window the existing recovery point matched the quiesced application. Verification covered archive hashes, a disposable PostgreSQL restore and row-content fingerprints, every upload and Chroma file checksum, and a disposable Chroma restore in the deployment runtime. Only the app container was replaced. The PostgreSQL container and start time, database revision `e5f6a7b8c9d0`, row fingerprints and file inventories were preserved. All three health routes returned 200 with matching request-completion logs. The live schema and the local frontend origin's authenticated PDF preflight passed. The model mount remained read-only with hybrid retrieval, Top-K 5 and one worker. The audited previous app image and compatible Compose override remain available for rollback.

Interactive generation and PDF viewing on live user documents are left for manual testing. Exact native page jumps have been verified on Windows Chrome and Edge. Native mobile and other desktop viewers remain unverified. Legacy citations without a trusted document UUID retain their excerpts without guessed navigation. Opening the cited page provides provenance and does not independently verify the answer.

## Application-controlled PDF reader

The original reader used browser PDF controls to avoid a rendering dependency
and to reuse authenticated file delivery. Manual acceptance testing exposed the
limits of that approach. The Sources panel clipped controls, zoom was difficult
to reach and a citation for physical page 311 could lead to instructions for
manual navigation. Synthetic browser checks of page fragments had verified
specific browser configurations and missed the practical reading experience.

The frontend now uses Apache-2.0 PDF.js directly, pinned as
`pdfjs-dist@6.5.438`. The React-PDF 11 line requires React 19 and a matching
PDF.js worker. Direct integration kept React 18 and Vite 5 and added only one
direct dependency. Build with a supported Node version of at least 22.13.
The standard production build used Node 24.22.1. Vite serves the lazy renderer
and matching worker locally. PDF bytes stay on the authenticated app-to-browser
path. The reader opens a wide modal from Sources or the document library and
offers a full-screen layout, exact physical-page jumps and canvas zoom controls.

Only one page is painted. The viewer caps zoom at three times fit width and
bounds backing canvases to 4096 pixels per edge and eight million pixels.
Rendering jobs cancel on navigation and resize. Closing or switching documents
aborts any outstanding fetch, destroys the parser and worker and revokes the
download URL. The renderer disables annotations, XFA and WebAssembly and
omits scripting and external resource loading. The original remains available for authenticated download.
Canvas provides a visual page with an accessible page label. Text selection,
interactive PDF forms and a screen-reader text layer are outside this reader's
scope. PDFs that depend on unbundled font or character-map resources may render
differently. The endpoint still delivers the full file before rendering.

Chrome displayed distinct synthetic page pixels at desktop and 320 px widths.
The loopback fixture had 320 physical pages and intentionally reported a
smaller ingestion page count. Checks covered direct page 311, repeated cited
page hops, a blank page, different UUIDs sharing one long filename, zoom and
fit width, out-of-bounds input, full-screen mode, authenticated download,
unavailable and malformed PDFs, expired-session redirect, stale fetch
cancellation, worker and Blob cleanup, and preserved chat and draft. The focused eligibility suite passed
24 tests with two existing Pydantic warnings. The production build passed with
Vite's chunk-size notice for the lazy renderer. The built reader module was
about 558 kB minified and 170 kB gzip. The worker was about 1,328 kB on disk and 394 kB in a local gzip check.
A 68-byte module supplies the worker URL. Vite warns because the reader module
exceeds its 500 kB threshold. The renderer and worker add download cost on the
first PDF open. The workspace starts without requesting these assets. npm audit
surfaced advisories in existing dependencies and none in the added PDF.js tree.
The Edge headless run aborted before reaching the test app. Live documents and
physical mobile browsers remain for acceptance testing.

A Chrome smoke check against the existing Vite development server observed
no renderer, worker or PDF requests on workspace startup. Opening a synthetic
citation loaded the renderer and a same-origin worker and painted the expected
canvas pixels. The browser supplied authenticated synthetic responses locally.

The dependency review checked Mozilla's published npm advisories. The pin
includes the fixes released in 4.2.67 and 6.2.108. PDF.js 6.5.438 does not
consume the former `isEvalSupported` option. The reader omits the scripting
sandbox and interactive annotation layer and supplies no remote resource URLs.
The existing backend retains document authorization and deletion enforcement.
[Mozilla advisories](https://github.com/mozilla/pdf.js/security/advisories)

For future viewers, verify the request waterfall as well as the build graph.
Pin the parser and worker together, limit page rendering separately from file
transfer, and verify real page pixels against a fixture with blank pages and
distinct page markers. Test the reading layout and keyboard controls where
users actually open documents. Manual acceptance of the replacement is pending.

## Deterministic contextual query rewriting

Generation had access to recent user turns while retrieval received the literal
follow-up. Q&A now resolves a narrow “How does it work?” or “What does it do?”
reference using a bounded explicit definition in the most recent substantive
user turn. It replaces the pronoun only and keeps the original search string
when the form, topic or length is outside the rules. The rewrite feeds the
existing single retrieval call. The original question still drives the answer,
storage and excerpt selection. Ownership, collection eligibility and citation
attribution stay within their established paths.

A frozen synthetic hybrid comparison moved two judged contextual cases from
misses to rank one. It observed no judged losses or unexpected rewrites.
All 126 focused tests passed, with two existing Pydantic deprecation warnings.
The results support this narrow checkpoint and leave broader retrieval quality
open. [Pilot methodology and per-case results](../retrieval-evaluation.md#deterministic-contextual-rewrite-pilot)

For future RAG changes, keep the user question, search expression and evidence
distinct. Test the pipeline seam with a paired corpus and independent labels
before broadening a rewrite rule. Keep context useful for reference resolution
without promoting it to evidence. Any later provider-based rewrite needs a
single shared attempt budget and deadline with generation. The current helper
allocates a fresh budget per call, which could double the default four attempts
and 45-second provider deadline if called twice.

## Corpus-aware terminology expansion

BM25 already has the terminology source text in memory during index creation.
We used that build boundary for a capped sidecar keyed by current collection,
with canonical source UUIDs checked against SQL on each use. This avoids a new
ingestion pipeline and per-request document scans. It adds work during
enabled cache builds and requires conservative fallback for ambiguity or
invalidated snapshots. Keep search aliases separate from evidence and carry
definition provenance through any cache that depends on document lifecycle.

All 180 focused tests passed with two existing Pydantic deprecation warnings.
The paired pilot evaluated one added query with primary-weighted rank fusion.
Document support stayed flat, and the second search added work. Expansion
remains opt-in. This fixture already had perfect Recall@5 before expansion.
It shows that the tested strategy did not help these cases, while leaving
open whether harder vocabulary mismatches would benefit.
[Pilot results](../retrieval-evaluation.md#corpus-aware-query-expansion-pilot)

## Answer evidence provenance

Capture provenance at the final evidence selection boundary and store it
atomically with the answer. Retrieval diagnostics and displayed excerpts serve
different purposes. Store versioned references and exact-text fingerprints
instead of duplicating passage contents. Keep public response fields separate
from internal evidence metadata.

The resolver checks all referenced chunks and will re-resolve evidence in a
fresh transaction before a future assessment is returned. The resolver takes
no row locks. End its short read transaction before any future provider call.
Logical deletion blocks new resolution. A deletion committed during judging
suppresses results when the final recheck detects it. Provider payloads
already sent cannot be recalled, and the final check cannot revoke bytes
already delivered to the client.

Disposable PostgreSQL 16 verified upgrade, SQL nulls on old messages,
manifest-bearing writes, downgrade, and re-upgrade. The focused
PostgreSQL/Chroma run passed all 10 cases, and 186 related unit tests passed.
The broader integration rerun recorded 85 passes and one failure.
`test_busy_collection_does_not_starve_later_document` in
`tests/integration/test_phase1a.py` failed at
`assert db.get(Document, later_id) is None`. The test holds the artifact lock
for a collection with 16 queued document deletions, queues a later document in
a second collection, and runs cleanup twice with the clock advanced by one
poll interval between passes. The later document row remained after pass two.
The same assertion failed in a disposable PostgreSQL 16 and Chroma run from
unchanged base commit `3ff0b56`, running the integration module in order and
stopping at the first failure. Cleanup scheduling investigation is deferred.


## Bounded internal answer assessment

The assessor reuses the provenance resolver and the existing asynchronous Groq
transport. It reads the saved answer and original evidence in one short-lived
session, closes it during provider work, and checks both again in a fresh
transaction before releasing an assessment. The path is internal and disabled
by default. The ordinary chat attempt and time budgets are unchanged.

Structured output is restricted to one completion and validated locally.
Every nonblank answer segment is accounted for using exact Unicode offsets.
Claims carry label-specific reference lists, and conflicts retain both evidence
directions. The backend builds claim text and aggregate counts from valid
spans and judgments. Operation logs carry an ID, configured model, attempt
count, duration, usage if available, evidence and claim counts, and fixed
outcome categories. They omit answer and passage text, identifiers from the
source material, and raw provider errors.

This is a reusable pattern for model-assisted evaluation. Capture the
authoritative inputs once, validate the model's references to them, release
database locks before remote work, and check eligibility again before exposing
results. Revalidation cannot recall an already transmitted snapshot.
Schema validity, exact span checks and source integrity leave semantic
entailment and completeness to a separate calibrated evaluation. See the
[proposed human-reviewed pilot](answer-evaluation.md#frozen-synthetic-semantic-pilot).

The focused verification, Groq adapter, provenance and document-eligibility
suites passed 138 tests with two existing Pydantic deprecation warnings. After
adding cancellation, deadline and SDK transport checks, all 36 dedicated
verification tests passed. HTTPX mock transport observed one request each for
redirect, rate-limit and server-error responses. Fresh-session evidence
checks used a disposable SQLite database. This checkpoint sent zero live Groq
requests. Live compatibility, token usage, latency and semantic accuracy
remain unmeasured.

## Synthetic answer-assessment pilot preparation

Prepared 24 fictional saved answers with 29 provisional AI-generated claims
and a worksheet in four batches of six. The draft includes 10 supported,
3 partially supported, 9 contradicted and 7 insufficient-evidence claims. It
covers scope, quantities, paraphrases, factual premises in recommendations,
conflicting sources, prompt injection, multi-passage evidence and omissions.
Zero cases have been human-reviewed. The fixture has yet to be frozen.

The offline scorer separates matched-only classification from end-to-end
classification. Missing gold claims count against end-to-end recall, including
those in failed or unsent cases. Invented and duplicate predictions count
against precision. A reviewed one-to-one mapping handles paraphrases and the
source rubric allows alternate admissible combinations. Fabricated records
have a separate mode and cannot yield a pilot verdict. See the
[scoring and future execution procedure](answer-evaluation.md#offline-scoring).

All 24 cases passed the actual local verification input gate without invoking
the provider. The conservative input estimates, including the framing
allowance, ranged from 4,463 to 4,696. They are distinct from measured Groq
token usage. The 17 new offline scoring tests and 36 existing verification
tests passed together. No production prompt, adapter or verification setting
changed, and zero provider requests or semantic evaluation runs were made.

### Human review and claim decomposition

One reviewer with AI assistance reviewed the original 24 cases before predictions. Eighteen judgments were accepted unchanged. The six approved corrections clarified bench failure, offline scanning versus printing, local storage versus export, reservation versus delivery, online report saving, and tray-to-rack retention. The revised original set contains 32 claims and no partial-support claims. Three new draft cases each test one property over a partly evidenced scope. With those additions the draft contains 35 claims in 27 cases. The six revisions await final confirmation and the three additions await first review. No independent second review or agreement measurement took place.

The mandatory joint-evidence denominator now includes SEM18 and SEM20. SEM19 retains both admissible evidence options and stays outside that denominator. Thresholds remain unchanged. All 17 focused offline scoring tests passed, including production input gating, span and reference validation, omission and invented-claim penalties, and failed or missing outcomes. No provider requests or judge predictions were made.

### Frozen semantic fixture and offline capture

The reviewer approved SEM25 and SEM26 unchanged, approved revised level-shelf wording for SEM27 and confirmed the six earlier changes from the implementation report without independently inspecting the revised fixture bytes. All 27 cases are now confirmed by one reviewer with AI assistance. Twenty were approved unchanged and seven with corrections. There was no second reviewer, agreement measurement or judge output during annotation.

The frozen set contains 35 claims across all four labels. SEM18 and SEM20 form the mandatory joint-evidence denominator. SEM19 also accepts a standalone source. The predeclared gates are unchanged. The offline-only capture uses the production verifier, isolated SQLite and the real SDK with a mock HTTP transport. A fabricated claim-free acknowledgement exercises validation and evidence rechecking. See the [reproducibility manifest](answer-verification-reproducibility.json) for exact fingerprints, configuration and input estimates. Raw bodies remain outside Git. No live requests or semantic measurements were made.

### Live semantic pilot outcome

The frozen pilot made exactly 27 hash-checked, durably reserved requests to
GPT-OSS 20B without retries. All returned HTTP 200. The production validator
accepted 16 and rejected 11. Provisional alignment yielded 15/35 claim
coverage, matched-only macro F1 0.664, end-to-end macro F1 0.405, source
precision 10/17 and mandatory joint coverage 0/2. Human alignment is pending.
The fixture, scorer, judge and acceptance thresholds remain unchanged.
See the [live pilot results](answer-evaluation.md#first-live-semantic-pilot)
for token usage, latency, error breakdown and gate outcomes.

### Bounded verification improvement

The original GPT-OSS 20B run remains recorded with 16/27 assessments accepted
and 11 rejected. The fixture now serves as a regression set. The candidate
uses strict structured output from configurable GPT-OSS 120B by default.
Python derives IDs, offsets, counts and unassessed segments from exact quotes.
The wire contract omits generated offsets and free-text explanations. The
evidence checks, fresh-session revalidation and one-attempt limits remain.

The ten fixed regression requests were captured offline with the actual SDK
and screened for exact synthetic content. The [candidate manifest](answer-verification-candidate-payloads.json)
records their hashes. No candidate predictions or live requests were made.

### Paired verification decision

The ten-case GPT-OSS 120B candidate produced two complete, five rejected and
three incomplete assessments, versus seven complete, three rejected and zero
incomplete for GPT-OSS 20B on those same cases. Five candidate outputs cited
evidence IDs as answer-quote segment IDs. Provisional extraction fell from
7/13 to 4/13 and end-to-end macro F1 from 0.402 to 0.250. All ten candidate
requests were hash-checked, reserved before sending and returned HTTP 200.
No attempts were retried. Keep verification disabled and move on to OCR and
multimodal RAG. The [paired results](answer-evaluation.md#paired-development-regression-results)
record the unchanged gates, telemetry and remaining SEM05 alignment question.
Even crediting SEM05 to one gold claim would raise candidate extraction only
to 5/13, so the unresolved alignment cannot change the rollout decision.
The focused verification and scoring suites passed all 54 tests before the
live regression check. The closeout reviewed those results without rerunning
the suites. The internal assessor remains disabled by default and the normal
answer-generation path is unchanged.

### Collection-wide multimodal local rollout

Deployed the audited `incite:multimodal-e8b7688` image on the local Compose
project. The previous Release 3 image and compatible Compose overrides were
retained. The app was already stopped, and we started the existing PostgreSQL
container without recreating it. A fresh coordinated backup captured PostgreSQL,
uploads, Chroma, and the private runtime configuration before the backfill.
Disposable verification matched PostgreSQL row fingerprints and restored
revision, upload and Chroma archive inventories and checksums, and Chroma SQLite
and full-text index integrity. The previous Release 3 runtime passed its health
checks against the restored copies.

The unstarted candidate passed immutable-image and mount verification. The
one-shot backfill ran with the application offline. It completed for all 57
eligible documents and published 1,883 figure records in 17 collection
namespaces. The 20 existing text collections and their 5,543 indexed passages
matched their pre-backfill fingerprints. PostgreSQL row fingerprints, evidence
manifests, and upload checksums also matched after startup. The PostgreSQL
container identity and Alembic revision `f6a7b8c9d0e1` were preserved. No live
database migration was needed.

Instrumented readiness took 28.656 seconds after launch. All three health
endpoints returned HTTP 200 internally and on localhost. Their request IDs
matched structured completion events, and the running mounts matched the
pre-start snapshot. Vite served the committed workspace at
`http://localhost:5173/`, and the backend accepted that frontend origin.
Visual Q&A remains consented per message. No live generation requests were
made during the rollout.

The six manual acceptance checks cover discovery, cross-document comparison,
mixed evidence, region highlighting, backfilled uploads, and ordinary text
Q&A. None of the prepared fictional fixtures was already uploaded, so the
fictional existing-document case still requires that prerequisite. The
existing-document backfill itself was verified through completion markers.
Live manual acceptance is pending. A–C comparative retrieval performance
remains unmeasured. [Rollout and acceptance procedure](figure-catalog-rollout.md)

### Chart scale preservation in visual evidence

The saved cross-document wetland comparison selected both intended nitrate
plots. Re-rendering their stored regions reproduced the transmitted PNG hashes.
The regions retained the bars and season labels, but neither included a full
numeric axis tick or the `mg/L` unit. The original plots show gravel nitrate
falling from 12 to 8 mg/L and reed-bed nitrate falling from 12 to 4 mg/L.

The shared figure renderer now recognizes regularly spaced grid lines anchored
in a detected vector plot. It uses nearby aligned ticks, axis units, and
unambiguous swatch-and-label legends to expand the crop within a fixed margin.
It retains the original region when ownership of the extra area is uncertain
or the expansion would encroach on another figure. Raster crop handling and
rendering budgets are preserved.

The catalog retains its original locator boxes. Both automatic and manual
requests refine them at render time and pass the same final coordinates to the
PNG renderer, citation overlay, and version-3 evidence manifest. Existing
catalogs require no backfill. Saved citations and historical manifests keep
their original regions and hashes.

Offline checks passed all 49 visual Q&A tests. The local candidate rendered both
original fictional wetland PDFs with the full scales and units, and the gravel
crop excluded the turbidity subplot. Regression fixtures checked swatch legends
and citation restoration. The frontend highlight helper verified both candidate
coordinates against their PDF bytes and projected them at 1× and 2× zoom.
The candidate was prepared for review without a rollout or provider calls.

### Wetland comparison source attribution

After the crop correction rolled out, the manual wetland comparison read the
numeric values correctly but assigned them to the wrong treatment cells. The
saved version-3 manifest and an offline reconstruction through the deployed
adapter matched image 1 to `V1` and `wetland-gravel.pdf`, and image 2 to `V2`
and `wetland-reed.pdf`. Both reconstructed PNG hashes matched the manifest.
The request lists each source ID, filename, and caption field in image order
and tells the model to use that order. The caption fields were empty for both
crops because neither had a matched caption.

The observed swap is a vision-model reasoning limitation. Correct payload
ordering and valid citation labels establish evidence identity, while the
model still has to assign the values it reads to the correct source. No
application code changed, and this check made no provider requests.

### Multimodal milestone closeout

The local crop correction shipped as `bc2e21c`. The coordinated backup passed
disposable restore verification. Pre-start and running mounts matched, and
PostgreSQL row fingerprints, uploads, and Chroma files were preserved without
a new backfill. All three health endpoints passed internally and on localhost,
with correlated request IDs. The frontend was available for manual acceptance.

The 49 focused visual Q&A tests passed. Offline checks verified complete axes
and units on both wetland crops, excluded the neighboring turbidity chart,
and checked highlight coordinates and saved provenance. In manual testing,
automatic discovery returned May at 16 mg/L. Mixed synthesis correctly combined
that chart with the 12 mg/L permit limit to report a 4 mg/L exceedance. Their
saved version-3 manifests and citations matched the reproduced evidence.

Cross-document reasoning did not pass manual acceptance. After the crop fix,
the answer still swapped the gravel and reed-bed values with both images
correctly ordered. Separate failed attempts were classified as rate limiting
and invalid output. The logs do not establish a specific quota window or the
exact invalid-output subtype. Figure discovery still depends on searchable
labels and nearby text. Correct citations establish which evidence was supplied
and selected. They do not establish that the model interpreted it correctly.
A–C comparative retrieval performance remains unmeasured.

The multimodal development milestone is closed under a feature freeze. The
cross-document reasoning failure remains a documented limitation of the
portfolio release. [Figure catalog design](../figure-catalog.md) ·
[Rollout and acceptance procedure](figure-catalog-rollout.md)

## Repository simplification

Retired the internal answer verifier, optional corpus-aware query expansion,
and CrossEncoder reranking. The experiments addressed useful questions, but
their measured outcomes did not justify maintaining separate runtime paths
for this portfolio project. Saved outcomes, standalone fixtures, the offline
verification scorer, and ADR 007 remain available. The [codebase guide](../codebase-guide.md#retired-experiments)
records the historical revisions and the limits of payload fingerprint reproduction.

Hybrid MiniLM and BM25 retrieval still fuse ranks with RRF. Vector-only mode
remains available for comparisons, and deterministic contextual rewriting,
figure discovery, mixed-evidence synthesis, and historical evidence readers
remain active. Existing manifests and migrations require no change.
Installations using the retired retrieval mode must select hybrid or vector.
HTTPX is now declared at the already resolved 0.28.1 version because the
provider adapter imports it directly. The existing MiniLM and frontend
dependency stacks are retained.

Removed the obsolete ingestion debug runner and wrapper, dead styles,
deployment configuration, and unlinked legacy assets. The portfolio images
and diagram remain available. The [codebase guide](../codebase-guide.md)
describes the current execution paths and where to start reading.

Offline verification on Windows used Python 3.11 and a disposable PostgreSQL
16/Chroma run with mocked provider calls. The unit suite passed 505 checks
and skipped one Tesseract runtime check. The integration suite passed 83
and failed two checks. The collection-rename assertion compared GET and
PATCH response shapes and encountered the GET-only visual capability field.
The rename mismatch reproduced on the unchanged `7fc3182` revision. The
busy-collection cleanup assertion found the later document still present
after the second cleanup pass. It passed in the two-case baseline rerun and
in a focused rerun on the cleanup tree. The earlier failure at the same
assertion on `3ff0b56` is recorded above.
The Vite build passed with the existing PDF.js
chunk-size warning. No live generation or model experiments were run.


Final review corrected the collection rename test to check the two published
response contracts. GET returns the collection detail and visual capability
flag. PATCH returns the collection summary used by the library. The test
still checks the unchanged document list, sessions, paths, and vectors.
All five targeted rename, ownership, and deletion-order cases passed with
disposable PostgreSQL and Chroma. The cleanup scheduling test remains in the
suite. Its full-run failure and isolated passes are recorded above.
