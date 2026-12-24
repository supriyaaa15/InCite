# InCite architecture

[Local setup](../README.md#run-locally) · [HTTP API](api.md) · [Database schema](database.md) · [Deployment](#deployment)

![InCite system overview from browser and API through PDF indexing, hybrid retrieval, and cited text and visual answers](architecture-overview.svg)

## Application and storage

The React/Vite frontend calls the FastAPI API with a Bearer token. API routes validate requests and enforce resource ownership with the service layer. Services orchestrate ingestion, retrieval, and generation. SQLAlchemy models and repositories represent and query PostgreSQL records. Alembic manages schema migrations.

- **PostgreSQL** is authoritative for accounts, ownership, document readiness, deletion state, chunk records, chat history, and query logs.

### Account settings and session revocation

Signup requires a trimmed full name of 1–100 characters. Migration
`e5f6a7b8c9d0` follows `d4e5f6a7b8c9` and adds nullable `full_name` and
non-null `auth_version` with a database default of 0. Existing rows and
ownership relationships are preserved. Follow the deployment migration
sequence below and verify the new revision before starting the updated app.

- `GET /auth/me` returns the account ID, email, creation time, and nullable full name.
- `PATCH /auth/me` accepts `full_name` and returns the updated profile. The authenticated token determines which row can be updated.
- `POST /auth/me/password` accepts `current_password`, `new_password`, and `confirm_password`, returning HTTP 204 on success. An incorrect current password or password reuse returns HTTP 400. Invalid input returns HTTP 422 with input values removed.

Password hashing uses bcrypt. New passwords require at least eight characters
and at most 72 UTF-8 bytes. The password update matches the authorized
row and its observed version, then replaces the hash and increments the
version in one conditional PostgreSQL update. A competing update against the
same version cannot overwrite the winner. All protected routes compare the
signed token version with PostgreSQL. Pre-upgrade tokens without a version
are treated as version 0. Revocation applies at the next authorization check
for each request. A request already authorized may finish.

Downgrading removes stored profile names and session versions. If a
downgrade is necessary, rotate the JWT signing secret before serving traffic
to prevent previously revoked tokens from becoming valid again.
- **Embedded Chroma** stores embeddings, searchable chunk text, and metadata in a per-collection cosine index. Reads use a native, non-creating collection lookup.
- **Local filesystem** holds the original PDFs under `UPLOAD_DIR` and Chroma data under `CHROMA_PERSIST_PATH`.
- **In-process BM25 indexes** are built lazily from Chroma text and cached per collection. Ingestion and deletion invalidate affected indexes.

### Collection names and chat titles

`PATCH /collections/{collection_id}` updates `name` and returns the existing
collection response. `PATCH /sessions/{session_id}` updates `title` and
returns the existing session response. Both endpoints require authentication,
trim surrounding whitespace, and reject blank values. The limits are 200
characters for a collection name and 120 for a chat title. Duplicate collection
names remain valid. An unavailable or foreign ID returns the same 404 response
as a missing ID.

Collection renaming takes the same owned-active row lock used to coordinate
logical deletion. A rename that waits behind a committed deletion returns 404.
Chat renaming applies one update scoped to the session UUID and owner. If a chat
has already been deleted, the update finds no row. An owner can still rename an
existing chat retained under an archived collection, consistent with the
existing history API. The first message sets a title only when it creates a
session, so subsequent messages preserve a manually assigned title.

Keep display labels separate from resource identity. The PATCH operations write
the existing `collections.name` or `chat_sessions.title` fields. Upload paths,
Chroma collection names, and workspace URLs use UUIDs. The changes need no
schema migration, file movement, or index rebuild.

## Ingestion and retrieval

Upload validates the PDF and creates a `processing` row. A FastAPI background task extracts text page by page with PyMuPDF, splits it into overlapping word-based chunks, and embeds each batch with the cached SentenceTransformer. Ingestion writes Chroma rows and matching PostgreSQL chunks using the same canonical IDs. Successful ingestion marks the document `ready`. Failure records `failed` and attempts partial-artifact cleanup.

```mermaid
flowchart TD
    Browser["React / Vite"] --> API["FastAPI"]
    API --> Upload["Validate and register upload"]
    Upload --> PDF["Original PDF on disk"]
    Upload --> Ingest["Background ingestion"]
    Ingest --> SQL[("PostgreSQL")]
    Ingest --> Chroma[("Embedded Chroma")]
    API --> Chat["Authorize collection and session"]
    Chat --> Vector["Cached MiniLM query embedding and vector search"]
    Chat -->|"Hybrid modes"| BM25["BM25 keyword search"]
    Chroma --> Vector
    Chroma --> BM25
    Vector --> Eligible["Filter candidates by SQL readiness and deletion state"]
    BM25 --> Eligible
    SQL --> Eligible
    Eligible -->|"Vector mode"| Evidence["Eligible evidence"]
    Eligible -->|"Hybrid modes"| Hybrid["Fuse ranks and hydrate eligible BM25-only hits"]
    Hybrid -->|"Hybrid mode"| Evidence
    Hybrid -->|"Hybrid rerank mode"| Rerank["CrossEncoder with RRF fallback"]
    Rerank --> Evidence
    Evidence -->|"Usable evidence"| Provider["Native Groq SDK"]
    Evidence -->|"Empty evidence"| Refusal["Insufficient-context response"]
    Provider --> Response["Chat response and stored transcript"]
    Refusal --> Response
```

Hybrid is the default. See [ADR 007](decisions/007-hybrid-retrieval-default.md) for the evidence behind this choice. Set `RETRIEVAL_MODE=vector` for vector-only search or `RETRIEVAL_MODE=hybrid_rerank` to opt into CrossEncoder reranking. The service embeds each query as a one-element batch using the same cached MiniLM model as ingestion. Native Chroma returns ordered results with raw cosine distances. Retrieval uses the local, Pydantic-backed `RetrievedChunk` type for both vector hits and BM25-only hydration.

Hybrid modes search independent vector and BM25 pools. PostgreSQL checks candidate document IDs in a batch, excludes pending or unavailable documents, and supplies the filenames used in responses and prompts. Hybrid retrieval verifies hydrated chunk IDs and fuses candidates using their original ranks. Optional `hybrid_rerank` applies a CrossEncoder to eligible candidates and falls back to RRF order on reranker failure. A failed SQL eligibility check yields no evidence. See [ADR 001](decisions/001-postgresql-document-eligibility.md), [ADR 004](decisions/004-native-chroma-vector-retrieval.md), and [ADR 006](decisions/006-remove-langchain-core.md).

### Conservative digital-page reading order

PDF content order can alternate between columns. On pinned PyMuPDF 1.24.10,
a synthetic interleaved page also interleaves with `sort=True`. Ingestion
reuses a native text-only TextPage to obtain text and positioned blocks.
PyMuPDF already supplies enough geometry for this narrow case without adding
Docling's layout model or its runtime provisioning requirements.

The selector accepts upright pages with two similarly wide groups around
the page midpoint, a distinct gutter, and substantial vertical overlap.
Each column must contain at least two vertically nonoverlapping blocks.
One block can span both columns when it covers the body and sits above it.
If geometry is ambiguous, block text fails to reproduce native text apart
from whitespace, or layout processing raises, the worker returns the exact
native text. Accepted blocks are ordered by position, with the optional
title followed by left and right columns. Each block is emitted once even
when two blocks contain identical text.

Accepted chunks preserve blank lines between source blocks, including
headings that PyMuPDF emits as standalone blocks. Word budget, overlap and
serialization of ordinary native, fallback and OCR chunks are unchanged.
The original document UUID, physical pages and canonical chunk ID format
remain the same. Only new ingestion uses this rule. Existing chunks and
evidence manifests remain intact.

The rule does not reconstruct tables or handle general layouts, such as
sidebars, rotated text and pages with several column regions. OCR still
supplies plain text without geometry. Bounding boxes are used for ordering
only and are not stored for visual citations.

### Bordered digital table extraction

PyMuPDF's line strategy considers one upright, rectangular table per page.
It requires a simple internal header with unique labels, at least two data
rows and a column of numeric-looking values. Merged cells, side-by-side prose and
inconsistent cell geometry trigger the existing native or two-column
fallback. The extractor reconciles cell text with native word positions
and checks that removing the table blocks would account for every original
word in that region. Prose above and below remains separate, with the
existing two-column rule available to each band. A caption remains in
the prose once.

Accepted material is packed into whole-row chunks. Each row repeats its
header labels with the original numeric strings and units. A known empty
cell is serialized as two quotation marks. Tables whose cell text would be
ambiguous with the row separators or empty-cell marker use the existing
extraction path. Repeated rows remain distinct.
Row groups follow the existing word budget without row overlap. If one
row exceeds that budget, the page uses existing chunking. Prose continues
to use the normal overlap.

Table detection is skipped above 3,000 native words or 400 drawing items
per page. Validation accepts at most 300 cells. Those checks limit table
processing after native parsing and drawing inspection. They do not bound
PDF decoding time. The native text lock protects the shared table buffers
and glyph-height setting in pinned PyMuPDF 1.24.10. OCR and embedding run
outside that lock.

Only new ingestion uses this path. The worker keeps the same physical page
numbers, document UUIDs, canonical chunk ID format, evidence manifests and
citation interfaces. Scanned tables still enter through plain-text OCR when
eligible. Tables across pages, borderless tables, structural headers in
merged cells and table-region citations are outside this scope. The
[engineering log](engineering-log.md#docling-proof-of-concept-and-table-ingestion-decision)
records the isolated Docling comparison.

### Region-level visual citations

New visual answers and restored visual replies use the same projection of
the validated version-2 evidence manifest. The projection matches the
citation's document UUID and physical page and supplies only the figure ID,
rectangle and coordinate convention. The raw manifest and both content
hashes stay private. A version-2 message saved before this feature can show
its original region without a backfill. Text citations and figures with
missing or unusable provenance retain page-level navigation.

The PDF reader fetches the document through the existing authorized content
endpoint. The browser hashes those exact bytes locally and recomputes the
figure ID using the PDF hash, UUID, physical page and stored rectangle. The
overlay is omitted when the figure ID fails to match or the browser lacks
Web Crypto. Moving between figures in an open document reuses the loaded PDF.
Closing the reader releases its resources, and reopening fetches the PDF
again through the authorization checks.

Stored rectangles are in thousandths of a point measured from the top-left
of the unrotated PyMuPDF CropBox. The reader removes the PDF UserUnit factor,
adds the CropBox origin and flips the vertical axis into PDF coordinates.
PDF.js then applies its viewport rotation and scale. The overlay uses the
canvas's CSS dimensions, independent of its device-pixel backing buffer.
It scrolls the figure into view when needed, updates after rendering at a
new zoom or size, and clears when the reader leaves the cited page. An
obsolete render or verification cannot attach a stale overlay.

The highlight marks the figure region supplied to the vision model. It
does not identify which pixels support a particular claim or verify an
answer's factual correctness.

### Text-guided visual Q&A

The chat composer exposes Ask about figures only when the deployment
enables it. The chat request carries a per-turn consent flag and an optional
document UUID and one-based physical page. Normal text chat uses its
existing route through GPT-OSS. In visual mode, hybrid text results are
deduplicated by document and physical page. At most three candidate pages
are inspected. A user-selected page bypasses automatic retrieval.

PyMuPDF uses image placements and clustered drawing paths as candidate
regions. Automatic selection needs an unambiguous numbered-caption match. Small
and marginal elements, scan backgrounds and detected bordered tables
are excluded. Explicit page selection can resolve a missing caption when
only one readable figure region can be isolated. Ambiguous pages prompt
the user to narrow the selection. For pages with dense labels, competing
captions or inaccessible geometry the feature can decline. A figure crop
preserves nearby material where possible. There is no page-wide fallback.

The dedicated Groq request carries the original question, an optional
verbatim caption line and one inline PNG. The default candidate is
`qwen/qwen3.8-27b`. There is no automatic retry or model fallback.
Two turns per process can render or wait on the vision provider at once. A crop is capped at 1,600 pixels per
edge, 1.2 million total pixels and 1 MB before base64 encoding. The request
caps the question at 1,000 UTF-8 bytes, the serialized caption at 600
bytes and requested completion at 768 tokens. The default local wait
deadline is 25 seconds. These are client limits. They do not bound PDF
decoding time or guarantee that remote processing stops at timeout.

The original is opened using the same ownership, readiness and safe-file
checks as authenticated PDF delivery. Eligibility is rechecked before
provider handoff and under deletion locks before committing citations.
Rendering and inference hold no database transaction open. Deletion
suppresses an in-flight finding when the source is ineligible at commit.
Bytes already transmitted to Groq cannot be recalled. Rendered image
bytes remain in memory for the turn and are excluded from logs and storage.

The existing JSON column accepts a version-2 visual evidence manifest.
Each record contains an ID derived from document UUID, original PDF
SHA-256, physical page and region, with a separate SHA-256 for the exact
encoded crop bytes sent. The region uses top-left, unrotated PyMuPDF
CropBox-local coordinates in integer thousandths of a point. Rendering
applies the page rotation to that rectangle. The figure citation projects
the region as described under [Region-level visual citations](#region-level-visual-citations).
The provider may select only the request label V1. Historical version-1
text records remain valid and the text-only verifier rejects visual
manifests. No schema migration is needed.

This is text-guided multimodal RAG. Query-time vision uses original pixels
and avoids generating descriptions for every image at upload. Caption
generation, CLIP or SigLIP embeddings, and ColPali or ColQwen page retrieval
would change ingestion or indexing. They could help find uncaptioned
figures, but are outside this pilot. Model abstention and a valid source
label cannot guarantee correct visual reasoning.

### Selective scanned-page OCR

- Upload preflight checks PDF format, size, encryption and physical page count. The worker first tries native text on each page. On a textless page, a visible image placement covering at least 10% of the page triggers a grayscale render. An all-white or near-white raster is skipped. Other candidates go through the local English Tesseract CLI. Image bytes and recognized text travel through pipes. The original file is served unchanged.
- The default 200 DPI targets ordinary printed text. The 4-million-pixel cap reduces resolution on larger pages, one slot per process limits simultaneous rendering and recognition, and each Tesseract uses one OpenMP thread. The 20-second subprocess timeout and 100 scan-candidate limit bound attempted recognition per document. These bounds do not limit native PDF decoding time or total queue time. Configure them with the OCR settings in the environment example.
- During OCR, the worker releases database transactions and checks processing eligibility around expensive work. Readiness and chunk writes retain the existing deletion guards. An unreadable required scan, missing engine or language data, timeout, or exhausted page budget fails the document and invokes partial cleanup. A wholly blank PDF fails asynchronously with NO_EXTRACTABLE_TEXT.
- OCR output enters the existing page-local chunker with the original physical page and document UUID. Evidence fingerprints describe the indexed text, which can contain recognition errors. Native-text pages bypass OCR even when they contain additional image text. Small or tiled images can fall below the selection threshold. Handwriting, tables, diagrams and layout interpretation are outside this implementation. Existing indexes need no migration or automatic reprocessing.

### Context-aware Q&A retrieval

After collection and session authorization, conversational bypass and intent
classification, Q&A can resolve familiar singular follow-ups such as “How does
it work?” using the latest substantive user turn. The parser accepts a narrow
explicit definition form, copies the topic exactly and keeps constraints in
the follow-up. It uses bounded input and falls back to the literal question if
the topic is unclear or the user has moved on.

The search receives one string and returns up to five passages under the
default configuration. The original question still drives generation, saved
history and citation excerpts. Historical assistant text stays out of the
processor, and user history supplies search hints. Only fresh, eligible
retrieval results can supply citation evidence. The query rewrite event records
a decision, rule or fallback category and timing.

The current provider budget is scoped to a single invocation of generation.
A future model-based rewrite would need a shared request deadline and attempt
counter across the rewrite and answer. Calling generation independently for
both could permit eight attempts and two 45-second provider windows at the
current defaults.

### Experimental corpus-aware query expansion

Vocabulary mismatch can hide relevant evidence when a question uses an acronym
and a passage uses its full form, or vice versa. Contextual rewriting resolves
a reference inside the question. Expansion keeps that primary search and can
add one search with a verified terminology substitution.

With `QUERY_EXPANSION_ENABLED=true`, the hybrid BM25 build extracts explicit
`Full Form (ABC)` and `ABC (Full Form)` definitions from chunks already loaded
for indexing. Initials must match exactly. The sidecar shares the collection's
in-memory BM25 cache and invalidation on ingestion and deletion. It skips the
whole terminology snapshot above 2,048 chunks or 2 million characters rather
than omit possible competing definitions. At query time it checks at most 64
definition-source UUIDs against current SQL readiness and collection ownership
scope. It checks eligibility again after the second search. Quoted spans,
unmatched terms, multiple eligible substitutions and ambiguous definitions
use the primary result.

Vector and BM25 ranks still fuse independently within each search. Cross-query
fusion uses `weight / (1 + rank)` with weights 1.0 for the primary and 0.75 for
the expansion, plus at most one expansion-only result. Equal weights would let
a noisy first expansion hit tie the primary's first hit. The selected weights
give the primary precedence and allow a strong novel hit to compete lower in
the ranking. Canonical chunk IDs deduplicate evidence. Fusion changes ordering
only. The citation score keeps the native per-query RRF meaning and the
existing score threshold. A duplicate retains its primary score.

The final Q&A budget is still five by default. A degraded or unavailable
optional search falls back to the primary result after rechecking eligibility.
Primary infrastructure failures still propagate. Comparisons, recommendations,
vector-only retrieval and CrossEncoder reranking use their existing paths.
Events record counts, timing and fixed fallback categories. The flag defaults
to false based on the synthetic pilot. With expansion disabled, the BM25 build
checks the setting and stores an empty terminology field on the index. The
terminology module still loads when BM25 is imported. The disabled build performs
neither the extra text scan nor the terminology map allocation. These small
structural costs were reviewed in code and remain unmeasured.
[Evaluation](retrieval-evaluation.md#corpus-aware-query-expansion-pilot)

## Generation and history

Supported structured Q&A messages carry a private version 1 evidence manifest.
The same ordered evidence map drives prompt rendering and manifest construction.
Each entry records its prompt label, document UUID and filename, physical page,
chunk index, canonical identity, and SHA-256 of the exact UTF-8 passage.
Validated selected labels are stored separately from the full prompt set.
The message insert commits provenance and citations together. Migration
`f6a7b8c9d0e1` extends `e5f6a7b8c9d0` with one nullable JSON column.
Historical rows retain null with no provenance backfill. Downgrade drops
provenance while preserving message content. Migration verification used
disposable PostgreSQL. The local Release 3 rollout applied and verified this
revision. See the [rollout record](engineering-log.md#release-3-manual-acceptance-and-feature-freeze).

The internal resolver reads PostgreSQL and requires the full original passage
set, matching fingerprints, and ready documents in an active owned collection.
The immediate chat response includes the saved assistant UUID. Public chat
schemas omit the manifest, full chunks and fingerprints.

The internal answer assessor is disabled by default and has no route or UI.
It loads the saved answer and resolves the full original evidence in PostgreSQL,
closes that session, then asks one configured judge model for a JSON Schema
assessment. The saved answer and passages are untrusted data. The prompt tells
the judge to ignore their instructions and provides no executable tools.
Each nonblank Markdown line has a stable ID. The judge returns verbatim quotes
with those IDs and identifies wholly non-factual segments. Python resolves
unique quotes to half-open Unicode offsets, derives claim IDs, segment
accounting and counts, and rejects conflicting accounting or invalid references.
The verifier remains disabled by default and uses one configurable GPT-OSS
model, with GPT-OSS 120B selected for the candidate.

The assessor checks the original evidence and exact saved answer again in a new
transaction before returning claims. Evidence that changed or became ineligible
suppresses the assessment. The read and provider handoff are separate operations.
Deletion can race with transmission after the initial read, and neither
cancellation nor post-send revalidation can retract bytes already handed off.
Any future caller needs an authorized evidence-sharing policy for that boundary.
Assessments are transient. The service never updates the original message or
citations, queries Chroma, or retrieves replacement passages.

The service uses one request to GPT-OSS 20B with no retry, redirect, fallback,
or tools. Local waiting is limited to 18 seconds with a connection timeout of
at most three seconds. Two in-process slots bound overlapping operations. An
in-progress database read may finish after the caller stops waiting and holds
its slot until it exits. The provider may still process a request after local
waiting ends. See [Answer evaluation](answer-evaluation.md#internal-answer-assessment)
for model limits and the proposed semantic validation.

Q&A labels each score-filtered passage with a request-local ID such as `S1`.
The same ordered evidence map builds every retry's prompt and resolves the
model's `used_source_ids`. For a supported answer, valid selections become
cards in selection order using backend filenames, physical pages and excerpts.
Repeated references to the same canonical chunk produce one card. Distinct
chunks from a shared page remain separate. Missing or invalid attribution
never causes the service to publish all retrieved passages.

The API and stored message use the same public card list. The immediate response
can also display an attribution-unavailable notice for a supported answer with
no valid selections. History restores the cards and the notice ends on reload
because its status is live-only. The retrieval log still records the full
retrieval result. These selections are model judgments about evidence, and
individual claims still need independent review.

QA, comparison, and recommendation use the same eligibility checks. QA filters evidence by citation score and returns source filenames, page numbers, excerpts, and scores. Comparison and recommendation return their own structured fields. The provider sends a single user-message prompt through the official Groq SDK and validates named tool arguments with Pydantic. Services choose the fallback model order. See [ADR 005](decisions/005-native-groq-provider.md).

After collection and session authorization, a small whole-message allowlist answers standalone greetings, thanks, farewells, and InCite capability questions with fixed text. Both turns are saved in chat history. These replies use no retrieval or provider, create no retrieval log, and return no sources or suggestions. The response sets `is_conversational` so the workspace leaves the previous source selection in place. The composer still requires a ready PDF.

Prompts use fresh evidence for document claims. The service reads up to 30 earlier user messages and keeps up to three substantive turns in chronological order. Standalone Q&A prompts omit earlier questions. Wording that signals a follow-up can include those turns for context. Recognized conversational turns and all assistant replies remain available in the authorized transcript and are excluded from prompts. Empty eligible evidence yields the shared insufficient-context response without a Groq call.

## Deletion and recovery

The API commits deletion intent to PostgreSQL before acknowledging the request. Pending targets are hidden from active views and excluded by subsequent eligibility checks. A FastAPI lifespan worker discovers due requests at startup and polls for more. It uses a per-collection OS lock shared with uploads and ingestion, removes matching vectors and verified PDF files, and then finalizes the SQL changes. Failed work uses bounded backoff stored in PostgreSQL. Busy collection locks briefly defer work without counting as failures. The worker retries incomplete work after restart. Collection cleanup preserves the archive row and history. See [ADR 002](decisions/002-reliable-deletion-lifecycle.md).

### Private PDF delivery and citation navigation

`GET /documents/{document_id}/content` uses the same Bearer authentication as
document metadata. The document UUID selects a resource. Ownership of its
active collection authorizes access, and the document must be ready and free of
deletion marks. Missing, foreign, deleted, and unavailable files return a
generic 404. The API serves the original PDF with `application/pdf`, an inline
content disposition, and `Cache-Control: private, no-store`. It sends the full
file within the configured upload limit. Byte ranges are outside this contract.

The route shares the collection artifact lock with cleanup. It rechecks the
owner, collection, and document under database locks before opening the file.
The storage service confines the recorded path to the expected user and
collection directory. Linux opens components relative to directory descriptors
with no-follow flags. Windows checks for reparse points and verifies the final
path and file identity on the open handle before reading. Only an ordinary file
with a single hard link may be served. The route releases the locks before
network I/O and streams from that verified handle. New requests cannot begin
after logical deletion. A previously authorized read can finish, and bytes
already delivered to a browser cannot be recalled.

New Q&A citation cards include `document_id` from the selected retrieval chunk's
metadata. The live response and existing citation JSON use the same optional
field, so legacy citations remain readable without migration or backfill. The
UUID identifies the original file, and the one-based physical page comes from
ingestion. Blank pages can advance the physical page number without
contributing text. The text-bearing `page_count` is unsuitable as a
navigation bound. The reader passes the cited physical page to PDF.js and
validates it against the parsed
document's page count. The content endpoint still accepts a UUID and serves the
whole authenticated file.

Vite publishes the PDF.js module and matching worker as local assets and loads
them on demand. The client passes the authenticated bytes directly to PDF.js.
The worker parses them and the UI paints one canvas. Canvas dimensions are
limited to 4096 pixels per edge and eight million pixels total. A page change
cancels the previous render. A close or document change aborts pending delivery,
destroys the PDF loading task and revokes its download Blob URL. The reader
omits interactive annotations and PDF scripting and supplies no external
resource URLs.

Use the same pattern for private images or other uploaded files. Authorize
every read on the server, then confine and open a storage handle before turning
the file into an HTTP response. Keep bearer tokens, filesystem paths, and
mutable display labels out of resource URLs.

## Deployment

Run one application process and one replica per embedded Chroma store on local persistent storage with working OS locks. The backend Dockerfile sets `--workers 1` explicitly, including when `WEB_CONCURRENCY` is set. Persist both Chroma and uploads across deployments and supply credentials through the runtime environment. The frontend can be built separately with Vite and configured through `VITE_API_BASE_URL` and backend CORS settings.

For schema-changing upgrades, stop old writers, back up PostgreSQL, Chroma, and uploads, then run `alembic upgrade head` against the intended database. Confirm the revision before starting the new process. Check the liveness and dependency health status codes and confirm that due cleanup resumes.

### Container build and embedding model

For a walkthrough of the container decisions, measurements, and safe rollout
steps, see the [Docker engineering guide](docker-engineering-guide.md).

The backend image copies only application Python and Alembic files from a
default-deny build context. Dependency installation happens in a separate
stage using the existing requirements and CPU-only PyTorch. The runtime
image carries the virtual environment and backend source. Compose runs the
image without a source-tree bind mount, and keeps PostgreSQL, Chroma,
uploads, and the model snapshot on separate mounts. Use the native
development workflow for source reloads, or rebuild the Compose app image
after editing backend code.

Provision the public MiniLM snapshot once before starting the Compose app.
Run these commands from the repository root. The model volume is external
to Compose and persists across app recreation.

```text
docker build -t incite:local .
docker volume create incite_embedding_models
docker run --rm --mount type=volume,source=incite_embedding_models,target=/opt/incite/models --entrypoint python incite:local -m app.core.embedding_snapshot
```

Provisioning downloads only the approved files from
`sentence-transformers/all-MiniLM-L6-v2` at revision
`1110a243fdf4706b3f48f1d95db1a4f5529b4d41`. For offline provisioning, mount
an existing copy of the public snapshot read-only and pass its directory
with `--source`. The provisioner checks each SHA-256 and publishes the
directory atomically. It reuses a verified directory on repeat runs and
refuses to replace an incomplete or altered installed snapshot. The cache
needs about 92 MB separately from the image. To use another external
volume name, set `INCITE_MODEL_VOLUME` and provision that volume.

Docker runs MiniLM with `EMBEDDING_OFFLINE=true` and mounts the prepared
snapshot read-only. Startup verifies the files before the API accepts
requests. If startup reports `embedding_snapshot_unavailable`, check the
model volume and provision the pinned revision before starting the app.
The model still loads on first use. A lock prevents concurrent first
requests from creating multiple models in one process. Successful
initialization releases the lock for normal inference, and failed
initialization can be retried. Native development can download the pinned
default on demand, or can opt into the same offline settings. Hybrid mode
keeps the optional CrossEncoder weights unloaded.

### Operational diagnostics

Run `docker compose logs --tail 100 app` to inspect recent application logs. Use
`docker compose logs --follow app` to follow new events. Search for the request
reference shown in the interface or returned in the `X-Request-ID` response
header. InCite creates a new ID for each request, including preflights and
errors, exposes it through CORS, and ignores client-supplied IDs.

Application events use standard-library JSON logging on stdout. Set
`LOG_LEVEL` to control verbosity. The default is `INFO`. Request completion
records include method, route template, status and elapsed time. Retrieval
records include requested and actual modes, counts, stage timings and safe
degradation or dependency codes. Provider records include requested model,
responding model when available, format, attempt, status, outcome and duration.
Ingestion and deletion cleanup record per-attempt operation IDs and timings.
Operational logs omit request URLs, credentials, filenames, questions,
answers, passages, raw provider bodies and raw exceptions. Third-party log
output is suppressed by application logging configuration. The restricted
database query log still records retrieval evaluation data. Its write is
best-effort, reuses the request database session after chat persistence, and
rolls back independently on failure. An empty model field means no model answered.

The application owns provider fallback. The SDK sends once per attempt and
redirect following is disabled. The defaults are a 5-second connection
timeout, a 30-second wall-clock limit per attempt, a 45-second shared
generation deadline and four sends across all configured models and formats.
The remaining deadline can shorten an attempt. A shared-key authentication
failure or permanent configuration error ends the chain. Rate limits,
connection errors, timeouts and upstream failures can advance to the next
model without a same-model retry or an inline wait for a rate-limit reset.
Q&A can try plain output after an output-format failure. Comparison and
recommendation require usable structured output. The request thread stops
waiting at the attempt deadline, including when DNS cleanup outlasts it.
A cancelled call can still have reached the provider. The generation budget
does not include retrieval, database persistence, or response rendering.

`GET` and `HEAD /health` indicate process liveness. `/health/db` runs a
PostgreSQL probe and `/health/chroma` checks the shared Chroma client heartbeat.
An unavailable probe returns a redacted `503`. The Chroma heartbeat does not
verify index contents. Neither probe calls the LLM.

A known retrieval dependency outage before turn persistence returns a safe
`503`. A missing Chroma index for a collection with ready documents is
treated as unavailable. Successful empty retrieval still produces an evidence refusal. BM25
and reranking degradation retain their existing ranking fallbacks.
A saved provider failure uses the existing HTTP 200 chat shape with
`confidence="error"` and no citations or follow-ups. User authentication
retains its own status handling. Unexpected exceptions return a generic
`500`, with a live request reference where possible. The interface advises
checking history before resending when the save outcome is uncertain. Request
references on failed replies are live-only. Operational logging does not
provide cross-restart tracing, log retention, or idempotent chat submission.
Provider attempts use direct connections with a fresh HTTP client per attempt.

## Running tests

Use a Python 3.11 virtual environment with the project's requirements and
`pytest==8.3.5` installed. From the repository root in PowerShell:

```powershell
.\.venv\Scripts\python.exe -B -s scripts/run_phase1a_integration.py --unit
.\.venv\Scripts\python.exe -B -s scripts/run_phase1a_integration.py
```

The second command requires Docker Desktop's Linux engine. Add `--pull` if
the `postgres:16` image is unavailable locally. The integration runner starts
disposable PostgreSQL and Chroma storage, uses synthetic inputs and a mocked
Groq client, and removes its test container after the run.

## Known limits and future proposals

- Eligibility is a snapshot. A request past the eligibility check can still finish during concurrent deletion. Retained history can include old citations and excerpts.
- Cleanup assumes cooperating writers and one process per embedded store. See ADR 002 for recovery limits, including legacy artifacts with incomplete ownership data and Linux full-process crash verification.
- The [historical design journal](design-decisions.md) records earlier provider, hosting, and retrieval choices. See the [engineering log](engineering-log.md) for the verification associated with each milestone.
