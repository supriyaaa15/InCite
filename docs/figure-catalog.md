# Collection-wide visual Q&A

With visual Q&A enabled, successful PDF ingestion also builds a local figure catalog. PyMuPDF identifies bounded regions and extracts nearby text, available labels, obvious numbered captions, and top-of-page text. Each record links that description to a document UUID, physical PDF page, unrotated CropBox coordinates and a SHA-256 digest of the source PDF. Figure IDs also include the catalog version. No cropped images are stored.

The catalog uses a separate Chroma namespace per collection. It reuses the existing MiniLM model for dense ranking, the existing tokenizer for BM25, and reciprocal rank fusion for the two rank lists. The visual search runs independently of text passage retrieval, so a figure can be found even if its page did not rank in the text results. Unnumbered requests need matching content terms. Reused figure numbers with equally plausible matches abstain. The query renders at most two eligible crops, including two regions on one page or crops from different PDFs. If no catalog match is usable, the existing caption-guided path can still find a figure. Explicit PDF and physical-page selection keeps the original single-figure path.

## Backfill and deletion

Run the following with the application's configured storage, database, and pinned offline MiniLM snapshot. For an existing installation, schedule a maintenance window. Stop the app and its workers before invoking the one-shot command so the backfill is the only process writing the embedded Chroma store. Leave PostgreSQL running. Backfill does not run at application startup.

```bash
python -m app.services.figure_catalog
```

For Compose, first follow the [backup and app replacement procedure](docker-engineering-guide.md#10-safe-rebuild-rollout-and-rollback). Use the running deployment's project, Compose files, and reviewed image override for the one-shot job:

```bash
docker compose run --rm --no-deps --entrypoint python app -m app.services.figure_catalog
```

Keep the regular app stopped until the job succeeds and ready-document counts match. The job uses the existing database and mounts and makes no provider calls. Before restoring an older app image, verify that it knows how to clean up figure records. If it predates catalog cleanup, keep document writes paused while reconciling the derived figure namespaces. Preserve the text index.

Backfill streams ready document IDs in batches and skips completed catalog versions. The completion marker is written last, and partial records are excluded from search. Rerunning resumes after interruption or retries failures. A failed figure catalog build leaves the document ready for ordinary text use. Each pass catalogs at most 128 usable regions per PDF. Figures without searchable local text may be absent. No additional dependencies or database migrations are required.

Eligibility is checked before opening original PDFs, before provider handoff and again before saving findings. The existing collection artifact lock orders catalog publication against physical deletion. Durable cleanup removes the corresponding figure records and completion marker. Text passages are matched to the exact eligible SQL chunks before and after generation. The application releases database transactions before waiting on the provider. An eligibility change during the provider wait suppresses the answer and citations. Bytes already sent cannot be recalled.

## Synthesis and provenance

Automatic visual requests require per-message consent for sharing the question, source filenames, up to two crops and sampled passages with the vision provider. The adapter sends one bounded request, with no retries or fallbacks. It can include up to three passages of at most 450 UTF-8 bytes each. Text and figure labels occupy distinct namespaces. A supported result must select at least one supplied visual label, and every selected label must refer to evidence from that request.

The atomic assistant write stores selected citations and a version-3 manifest with exact PDF, PNG and caption hashes, canonical text chunk identities, and hashes of the original chunks and transmitted text samples. Public citations use trusted server metadata. The PDF reader uses the existing region coordinate and PDF identity checks. Version-1 text and version-2 visual messages remain readable. Ordinary text Q&A does not consult the catalog.

Caption, label and nearby text matching cannot reliably discover unlabeled or visually similar figures. The model may misread selected images or return incomplete answers. The catalog builds its lexical ranking from the eligible descriptors on each visual turn. Large-collection latency and memory usage have not been measured. A–C comparative retrieval performance remains unmeasured. Synthetic functional tests exercise the implementation without live provider calls.

## Verification

The focused visual Q&A suite passed 46 tests with disposable SQLite and Chroma, synthetic PDFs, and mocked embedding and provider calls for the catalog flow. The checks covered two-document retrieval, mixed citations and history, ambiguous captions, deletion during generation, and the provider request shape. The frontend production build passed with the existing PDF.js chunk-size warning. The production backfill, live multi-image generation, and browser navigation with a new mixed response were outside this run.
