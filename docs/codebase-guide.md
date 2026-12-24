# Codebase guide

InCite is a PDF research workspace. React handles collections, chat, and PDF navigation. FastAPI coordinates authentication, ingestion, retrieval, and Groq calls. PostgreSQL owns users, document eligibility, chat history, and evidence provenance. Embedded Chroma holds retrieval indexes. Original PDFs stay in the upload directory.

## Start here

| Area | Files to read |
|---|---|
| Application entry and routes | [app/main.py](../app/main.py), [app/api/document_routes.py](../app/api/document_routes.py), [app/api/chat_routes.py](../app/api/chat_routes.py) |
| PDF to index | [app/services/ingestion_service.py](../app/services/ingestion_service.py), [app/utils/pdf_processing.py](../app/utils/pdf_processing.py) |
| Question to answer | [app/services/chat_service.py](../app/services/chat_service.py), [app/services/query_processing.py](../app/services/query_processing.py), [app/services/retrieval_service.py](../app/services/retrieval_service.py), [app/core/llm.py](../app/core/llm.py) |
| Visual search and synthesis | [app/services/figure_catalog.py](../app/services/figure_catalog.py), [app/services/visual_qa.py](../app/services/visual_qa.py) |
| Browser workflow | [frontend/src/api/client.js](../frontend/src/api/client.js), [useWorkspaceChat.js](../frontend/src/hooks/useWorkspaceChat.js), [PdfViewer.jsx](../frontend/src/components/PdfViewer.jsx) |
| Data and operations | [app/models/](../app/models/), [app/repositories/](../app/repositories/), [alembic/versions/](../alembic/versions/), [Dockerfile](../Dockerfile), [docker-compose.yml](../docker-compose.yml) |

## Follow one PDF and one question

1. **Ingest.** The upload route checks collection ownership and validates the PDF, creates a processing record, and schedules ingestion. PyMuPDF extracts physical pages. Selective local OCR handles eligible scanned pages. Conservative layout and table handling preserve readable order and row associations. Word-based chunks retain physical page and document identity. MiniLM produces embeddings, and PostgreSQL and Chroma share canonical chunk IDs. The document becomes ready after text indexing succeeds.
2. **Retrieve.** Chat authorizes the collection and session. Q&A can rewrite an unambiguous follow-up for retrieval while retaining the original question. The default hybrid path combines MiniLM/Chroma and BM25 rankings with reciprocal rank fusion (RRF). PostgreSQL checks candidate readiness, deletion state, and collection membership. Vector-only mode remains available as an evaluation baseline.
3. **Generate and cite.** Eligible passages get request-local labels. The backend validates the labels selected by Groq and builds citations from server metadata. The assistant write stores the answer, citations, and applicable private evidence manifest together. PDF.js opens the authenticated original at the physical page. Historical citations can lack excerpts or region coordinates. See [Architecture](architecture.md#generation-and-history) for the storage and response contracts.
4. **Follow the visual branch.** When enabled, ingestion also stores caption, heading, and label descriptors in a separate figure catalog. It searches those descriptors with MiniLM, BM25, and RRF independently of passages. A consented turn can combine up to two eligible crops with text excerpts. Crops are rendered from the original PDFs on demand. Manual PDF and page selection remains a fallback. On cited visual regions, the reader verifies PDF identity before highlighting. See [Collection-wide visual Q&A](figure-catalog.md).

## Access and deletion

Read [auth_routes.py](../app/api/auth_routes.py) and [security.py](../app/core/security.py) for JWT handling and password-change revocation. Resource routes authorize ownership independently of the supplied IDs. Chat also validates session binding. Source responses and downloads use document UUIDs and trusted storage paths.

Read [deletion_service.py](../app/services/deletion_service.py) and [deletion_cleanup.py](../app/services/deletion_cleanup.py) together. Logical deletion makes a record ineligible before the worker removes its files and index records. Collection-level artifact locks order index publication against physical cleanup. Visual synthesis releases database transactions during the provider wait and checks the evidence again before saving. These safeguards are covered in the [deletion ADR](decisions/002-reliable-deletion-lifecycle.md).

## Configuration and tests

Start with [config.py](../app/core/config.py) and [.env.example](../.env.example). Key choices are hybrid retrieval, Top-K 5, one worker per embedded Chroma store, a pinned offline MiniLM snapshot, and opt-in visual Q&A with per-message consent. Docker copies an allowlisted runtime, mounts the verified snapshot read-only, and keeps uploads, Chroma, and PostgreSQL data outside the image. See the [Docker engineering guide](docker-engineering-guide.md).

Use the [test instructions](architecture.md#running-tests) for unit tests and disposable PostgreSQL/Chroma integration. Start with document eligibility, evidence provenance, and visual Q&A tests to see the failure boundaries. During interview preparation, skim older migrations, generated lockfile metadata, screenshot assets, historical benchmark tables, and rollout journals after understanding the current flow. Those files support upgrades, reproducibility, and operations.

## Retired experiments

Use a separate checkout at the indicated revision with its documented Python environment and disposable data. Historical commands refer to that checkout. The [retrieval evaluation](retrieval-evaluation.md), [answer evaluation](answer-evaluation.md), and [hybrid retrieval ADR](decisions/007-hybrid-retrieval-default.md) preserve results and limitations.

| Experiment | Historic revision and reproduction |
|---|---|
| Corpus-aware query expansion | `3ff0b56628c8eda7557d1ed5c6d77380fcec88ae`. Run `python scripts/evaluate_query_expansion.py` against its bundled synthetic fixture, with the verified offline MiniLM snapshot and temporary Chroma and SQLite storage described in the retrieval evaluation. |
| CrossEncoder reranking | `7fc3182d5f56d431ea95a98fccccdb62b7dfae44`. Use the historical `python scripts/benchmark_retrieval_chunk.py --compare --questions <labeled-questions.json>` with the approved labeled corpus, matching indexes and historical model artifacts. Use saved rankings to inspect results without loading models. The current CLI compares vector and hybrid only. |
| Internal answer verification | `14130042817bac2db61fb0d83ad1eb96cb582b4e` contains the original 20B engine. `599885235440c60be6ac1fc9e2caefa82b7a9868` contains the revised 120B engine and the mock-only capture CLI. In the candidate checkout, run `python scripts/capture_verification_payloads.py <fresh-directory-outside-repository>` to inspect the revised contract offline. Score saved reviewed captures with the retained `scripts/score_answer_verification.py` and frozen fixture. Use the versioned fingerprint manifests to distinguish saved payloads from newly captured ones. The committed baselines are implementation references. The baseline manifest fingerprints do not all match the original engine commit, and the candidate commit differs from its capture manifest for the evidence resolver file. These references alone cannot attest to byte-for-byte reproduction. |

Existing installations configured with `RETRIEVAL_MODE=hybrid_rerank` must switch to `hybrid` or `vector` before startup. Remove the old expansion, reranker, and verifier settings when next editing local configuration. This cleanup requires no data migration or reindex.
