# Changelog

## Unreleased

- Retired the internal answer verifier, optional query expansion, and CrossEncoder reranking. Hybrid retrieval remains the default and vector-only retrieval remains available for comparison. Historical results and reproduction revisions are in the [codebase guide](docs/codebase-guide.md#retired-experiments).
- Removed unused debug code, styles, sample PDFs, older screenshots, and Vercel configuration. Added a [codebase guide](docs/codebase-guide.md) for studying the active application.

- Closed Release 3 after manual acceptance and verified deployment of the approved fixes. The PDF reader and manual chart interpretation passed acceptance on the earlier local deployment. Automated checks covered the final backend prompt and context fixes. Live answer completeness on the final backend remains unverified. Automatic figure retrieval remains phrasing-sensitive, with manual PDF and page selection accepted as a fallback. Handwriting OCR remains limited and LLM answers can vary. Feature freeze remains in effect.

- Stabilized PDF reader rendering when scrollbars, zoom or the reading area change size.
- Asked visual Q&A to report individual category values and units, with any combined total labeled separately.
- Kept unrelated earlier questions out of standalone Q&A prompts while retaining context for follow-ups.

- Fixed visual Q&A for compact raster charts with a matching numbered caption. Named figures can take priority among the existing retrieved pages while ambiguous selections still ask the user to choose a page.

- Restored access to saved conversations with missing citation excerpts. Sources keep their original metadata and show that an excerpt is unavailable.
- Added rollout mount verification that compares Windows bind identities and preserves redacted candidate diagnostics before rollback.

- Highlight the original figure region when opening a visual citation in the PDF reader. Page-only navigation still works for older citations without recoverable region metadata.

- Added opt-in text-guided visual Q&A for PDF figures. A consented question can send one crop to Groq and return a citation to the original PDF page. Disabled by default.

- Added conservative bordered digital table extraction. Accepted tables keep each value with its column label in retrieval chunks.

- Corrected reading order for clear two-column digital PDF pages and preserved their text-block boundaries in chunks. Uncertain layouts retain native extraction.

- Added selective offline English OCR for newly ingested scanned PDF pages, preserving physical page citations and reporting incomplete recognition as an ingestion failure.

- Simplified the internal verification contract to exact quotes resolved in Python. The paired ten-case GPT-OSS 120B development check missed the original gates, so verification remains disabled.

- Save private prompt evidence fingerprints for supported structured Q&A and return the saved assistant message ID.
- Added a disabled-by-default internal answer assessor with bounded structured judging, exact answer spans and fresh evidence revalidation. The assessor has no public route or frontend integration.

### Research library and chats

- Added opt-in corpus-aware acronym expansion for hybrid Q&A. The synthetic pilot found no evidence coverage gain, so the default stays disabled.

- Q&A retrieval resolves a narrow set of singular follow-ups from the latest explicit user topic, with literal-query fallback for ambiguous cases.

- Added an authenticated PDF reader with direct physical-page navigation from new citation cards, adjustable zoom, fit width, full-screen reading and download. Older cards retain their excerpts.
- Added persistent collection and chat renaming to their action menus. Changes appear in the library, sidebar, and workspace while keeping document storage and conversation history tied to the same IDs.

### Deployment and startup

- Restricted the Docker build context and runtime copies to backend files and migrations.
- Pinned MiniLM's model snapshot, added verified offline provisioning, and reused it across app recreation.
- Serialized lazy MiniLM initialization so concurrent requests share one model.

### Operations

- Added privacy-safe JSON logs, server-generated request references, stage timings, and worker attempt events.
- Bounded provider execution with a shared retry and fallback policy across research answers, comparisons, and recommendations.
- Distinguished dependency outages from insufficient evidence. Readiness checks now return redacted HTTP 503 responses on failure.

### Chat

- Supported Q&A replies cite only the passages the model selects from its prompt. The backend validates those references and saves the resulting cards. If attribution is unavailable, the answer stays visible with a notice on the live reply. Reopened chats restore saved cards.

- Standalone greetings, thanks, farewells, and InCite capability questions use short built-in replies to avoid unnecessary document search and model calls. Substantive requests still use document retrieval.
- Workspace replies begin with the answer and keep source details in the Sources panel. Explore further suggestions use structured response data, fill an editable draft, and ask before replacing existing text. Suggestions are available with the current reply and are not stored in chat history.
- The workspace URL identifies the active chat, so refreshing restores its saved messages and source cards. New chat still opens an empty conversation.
- Chat validates structured Q&A replies before displaying them. Clarifications, insufficient-evidence replies, and failed generations have no citation cards. Retrieval diagnostics remain available internally. The model's support flag does not verify individual claims.

### Account settings

- Added signup names and shared Profile and Security settings for the library and workspace. Existing accounts can continue with their email as the account label and add their name later.
- Password changes verify the current password, enforce bcrypt’s 72-byte limit for new passwords, and invalidate previous sessions. The database resolves concurrent password changes so only one update can succeed for the same session version.

### UI redesign

- Added a responsive application shell, light, dark, and system appearance, and redesigned sign-in and registration. Invalid credentials stay on the form, while expired authenticated sessions redirect to sign-in.
- Redesigned the library and PDF management with collection search and sorting, single-PDF drag and drop, processing status, and deletion confirmation.
- Added a three-panel workspace with chat history, a scrollable conversation, and expandable sources for the selected reply. Tablet and mobile layouts use navigation and source drawers.
- Unified theme controls across sign-in and signed-in screens, compacted the shared account footer, and kept long sidebar lists scrollable. Desktop panel visibility is saved alongside widths. Chat deletion uses the shared confirmation dialog.
- Verified the production frontend against FastAPI, disposable PostgreSQL and Chroma, and real offline MiniLM embeddings. The browser journey covered PDF ingestion, retrieval, citation rendering, and durable deletion. Generation used a mocked LLM at the backend boundary. All 242 backend tests passed. Chroma logged a non-blocking PostHog compatibility warning. Native mobile keyboards, screen readers, and the live provider remain unverified for this release.

### Documentation

- Updated the README with a synthetic screenshot gallery, local setup, evaluation limitations, and release verification. The API, architecture, database, and frontend guides document the existing contracts.

### Deletion lifecycle foundation

- Document and collection deletion now records a durable request in PostgreSQL and returns `202 Accepted` with `cleanup_pending`. Pending targets disappear from active views and retrieval. Archived collection chats remain available through owner-only history endpoints.
- Upload registration and ingestion's SQL writes recheck deletion state under PostgreSQL row locks.

### Deletion cleanup and recovery

- A FastAPI worker removes pending document vectors and PDFs, then deletes their PostgreSQL rows and chunks. Archived collections keep their chat history. The worker resumes pending requests at startup and records bounded retries in PostgreSQL.
- Uploads, ingestion, and cleanup share a per-collection OS lock on the configured local Chroma volume. Cleanup preserves unsafe or untracked files for review.
- Busy collection locks briefly defer pending cleanup without incrementing the failure count, so unrelated documents can progress.
- The backend image explicitly runs one Uvicorn worker and excludes local configuration and runtime artifacts from its build context. The deployment guide now places backups and migration verification before application startup.

### Changed

- Retrieval uses validated `RetrievedChunk` values for vector hits and BM25 hydration. Queries call the cached MiniLM encoder directly.
- Chat generation now uses the official Groq SDK. The provider preserves the existing named tools, prompt bodies, model order, and retry and timeout settings.
- Vector retrieval now queries embedded Chroma directly with the existing MiniLM embeddings. It preserves result order, distances, and chunk IDs.
- Added independent vector and BM25 candidate pools, RRF over their union, and Chroma hydration for BM25-only hits. Hybrid retrieval is the default. Vector search and CrossEncoder reranking are explicit options.
- Switched chat generation from Gemini to Groq, with a configurable model fallback chain.
- The chunk benchmark replaces the document-level benchmark and requires an explicit labeled JSON file via `--questions`.

### Removed

- Removed the `langchain-groq`, `langchain-chroma`, and `langchain-core` dependencies.
- Removed the unused `langchain`, `langchain-community`, `langchain-google-genai`, and `google-genai` Python dependencies.
- Retired the original standalone Gemini and remote-Chroma RAG smoke script. The Phase 1A suite exercises the current application paths with disposable stores and fake model responses.

### Tests

- Added an opt-in Phase 1A suite that checks document eligibility and chat history against disposable PostgreSQL 16 and embedded Chroma.

### Fixed

- Malformed Groq tool arguments follow the parse-error path even if they contain words such as `quota`. Quota and timeout decisions use SDK error types, HTTP status, or structured provider codes.
- Phase 1A restricts new chat evidence to ready documents in the authorized collection. Vector search, hybrid search, and reranking exclude chunks whose documents fail the PostgreSQL check. QA, comparison, and recommendation reuse the existing insufficient-context response when nothing eligible remains.
- QA, comparison, and recommendation now use up to three earlier user messages to resolve follow-ups. Stored assistant replies stay in the visible transcript and are excluded from model prompts because their sources cannot be verified reliably.

See [the engineering log](docs/archive/engineering-log.md) and [ADR 001](docs/decisions/001-postgresql-document-eligibility.md).
