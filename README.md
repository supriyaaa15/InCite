# InCite

InCite is a workspace for asking questions about a collection of PDFs. Upload documents, revisit saved conversations, and inspect the retrieved passages alongside an answer. The application pairs a React interface with FastAPI, PostgreSQL, and embedded Chroma.

[Quick start](#getting-started) · [Architecture](docs/architecture.md) · [HTTP API](docs/api.md) · [UI design](docs/ui-design.md) · [Evaluation](#evaluation) · [Verification](#running-tests)

## Workspace

![InCite workspace in light theme with collection navigation, conversation, and sources for the selected reply](docs/screenshots/research-workspace-light.webp)

- **Navigation** shows the collection, ready-document count, document statuses, and saved chats.
- **Conversation** keeps Markdown answers, follow-ups, and the composer in the center. Comparison and recommendation requests return structured results.
- **Sources** show the filename, physical PDF page, and expandable excerpt from the selected reply's retrieved evidence. On smaller screens, navigation and sources open as drawers.

On desktop, navigation and sources can be resized or collapsed independently. The workspace saves their widths and visibility locally. Sign-in, signup, and authenticated pages share a compact light, dark, and system theme control. The sidebar account menu opens profile and password settings and provides a log-out action. All screenshots use fictional research material and a synthetic account.

### Interface gallery

**Workspace in dark theme**

![Three-panel workspace in dark theme with an expanded source excerpt](docs/screenshots/research-workspace-dark.webp)

**Library**

![Library dashboard with collection cards, a search field, and sort controls](docs/screenshots/research-library.webp)

**Document management**

![Collection documents with an upload area, page counts, and ready and processing states](docs/screenshots/document-management.webp)

**Mobile workspace**

<img src="docs/screenshots/research-workspace-mobile.webp" alt="Mobile workspace with conversation, composer, and navigation and sources controls" width="330">

## Features

- **Private collections and chat history.** JWT authentication and server-side ownership checks scope collections, uploads, retrieval, and chat history to the signed-in user.
- **Account settings.** Set or update your full name from the account menu. Changing your password requires your current password and signs you out on all devices. Existing accounts can add a name after signing in.
- **PDF management.** Search and sort collections, upload one PDF at a time by drag and drop or file picker, and track processing, ready, and failed states. PyMuPDF extracts text in the background and preserves physical page numbers.
- **Hybrid retrieval.** Chroma vector search finds semantic matches. BM25 finds exact terms. Reciprocal Rank Fusion combines the ranked candidates, with vector-only search and CrossEncoder reranking available as explicit options.
- **Evidence-aware Q&A.** PostgreSQL filters out ineligible documents before their text reaches generation. Q&A source cards identify the passages supplied with that answer. Source provenance helps readers locate evidence. Checking whether a passage supports a specific claim still requires review.
- **Durable deletion.** A PostgreSQL deletion request removes the target from active views and retrieval immediately. A worker retries physical cleanup of vectors and PDFs and resumes pending work on restart. Archived collection history remains available through owner-only history endpoints.

## Getting Started

### Prerequisites
- Git, Docker with Compose v2, and Node.js 22 with npm for the frontend.
- Python 3.11 for running backend tests outside Docker.

### Installation & Startup

1. **Clone the repository**:
   ```bash
   git clone https://github.com/supriyaaa15/InCite.git
   cd InCite
   ```

2. **Configure environment variables**:
   ```bash
   cp .env.example .env
   ```
   Set `GROQ_API_KEY` for live generation and generate a long random `JWT_SECRET`. Keep both in the backend environment. If using PowerShell, use `Copy-Item .env.example .env` to create the file for a fresh clone.

3. **Start PostgreSQL and build the backend image**:
   ```bash
   docker compose up -d db
   docker compose build app
   ```

4. **Migrate and confirm the database revision before starting the app**:
   ```bash
   docker compose run --rm app alembic upgrade head
   docker compose run --rm app alembic current
   docker compose run --rm app alembic heads
   ```
   Confirm that the current database revision matches the Alembic head.

5. **Start the backend and verify readiness**:
   ```bash
   docker compose up -d app
   curl http://localhost:8000/health
   curl http://localhost:8000/health/db
   curl http://localhost:8000/health/chroma
   ```
   Check that each response body reports `"status": "ok"`.

6. **Start the frontend interface**:
   ```bash
   cd frontend
   npm ci
   npm run dev
   ```
   Open `http://localhost:5173`. The frontend uses `http://localhost:8000` by default. For another backend origin, set `VITE_API_BASE_URL` before starting Vite or building with `npm run build`, and set the backend's `ALLOWED_ORIGINS` to include your frontend origin. Vite variables are visible to the browser.

> **Note on PostgreSQL Port**: Docker maps container port `5432` to host port `5433` to prevent conflicts with local PostgreSQL instances. A fresh installation needs the configured embedding model on first use. Keep model access available or supply cached MiniLM weights through `EMBEDDING_MODEL` for offline use.

### Deployment and upgrades

1. Stop every old application process that can write to the target stores. For the local Compose stack, use `docker compose stop app` and keep PostgreSQL available.
2. Back up the intended PostgreSQL database, the Chroma persistent directory or volume, and the upload directory while the old app is stopped. Keep the backups outside the Docker build context.
3. Build the updated image and run `alembic upgrade head` as a one-off command using the intended database configuration. Compose sets its own local `DATABASE_URL`. For hosted deployments, check the migration job targets the database the new app will use.
4. Confirm the migration succeeded and that `alembic current` matches `alembic heads` before starting the app.
5. Start the updated app with **one application process per embedded Chroma store**. The backend image explicitly uses `--workers 1`, which takes precedence over `WEB_CONCURRENCY`. Keep one replica per store and preserve this worker setting if overriding the startup command.
6. Check the app, database, and Chroma readiness endpoints above. Check cleanup logs and confirm that any known due deletion requests resume. Use a disposable environment and a synthetic document for a deletion smoke test.

The backend build excludes local environment files, uploads, default persistent storage, Git metadata, caches, and test outputs through `.dockerignore`. Supply runtime settings through the deployment environment. Keep private data stored under custom paths outside the build context.

## Tech Stack

- **Frontend**: React 18, Vite, React Router, React Markdown, and CSS
- **Backend**: FastAPI 0.115, Python 3.11, SQLAlchemy 2.0, Alembic 1.13, Pydantic 2.9, PyMuPDF 1.24
- **Database**: PostgreSQL 16 in Docker Compose and the integration suite
- **Vector search and retrieval** use embedded Chroma 0.5.15, `rank-bm25` 0.2.2, and `sentence-transformers` 3.2.0.
- **LLM integration** uses the official Groq Python SDK 0.37.1.
- **Infrastructure**: Docker, Docker Compose

## System Architecture

```mermaid
flowchart TD
    User([User / Browser]) --> Frontend[React / Vite Frontend]
    Frontend --> API[FastAPI Backend]

    subgraph Backend Infrastructure
        API --> Auth[JWT Authentication]
        API --> DB[(PostgreSQL)]
        API --> Ingest[PDF Processing & Chunking]
        API --> Retrieval[Retrieval Service]
    end

    subgraph Retrieval Pipeline
        Retrieval --> Vector[Vector search in Chroma]
        Retrieval -->|Hybrid modes| BM25[BM25 keyword search]
        Vector --> Eligibility[PostgreSQL ready check]
        BM25 --> Eligibility
        Eligibility -->|Vector mode| TopK[Eligible context chunks]
        Eligibility -->|Hybrid modes| Hybrid[RRF and BM25-only hydration]
        Hybrid -->|Hybrid mode| TopK
        Hybrid -->|Hybrid rerank mode| Rerank[CrossEncoder]
        Rerank --> TopK
    end

    TopK -->|Usable evidence| LLM["Generation via Groq SDK"]
    TopK -->|Empty evidence| Refusal["Insufficient-context response"]
    LLM --> Response["Answer with QA citations or structured results"]
    Refusal --> Response
    Response --> Frontend
```

## RAG Pipeline

The InCite end-to-end RAG execution flow operates as follows:

1. **PDF Ingestion**: Users upload PDF files into a selected collection.
2. **Text Extraction**: PyMuPDF extracts raw text and page numbers from uploaded documents.
3. **Chunk Creation**: Each page is split into chunks of up to 1,000 words with a 150-word overlap by default.
4. **Embedding Generation**: A cached local SentenceTransformer embeds chunks and queries with `sentence-transformers/all-MiniLM-L6-v2` by default.
5. **Vector Storage**: Embeddings and metadata are persisted in Chroma (`PersistentClient`).
6. **Candidate Retrieval**: Chat first authorizes the collection. Retrieval searches Chroma and, in hybrid modes, independently searches the collection's in-memory BM25 index.
7. **Eligibility and Ranking**: PostgreSQL verifies which candidate documents are ready in the collection and supplies their current filenames. Hybrid modes fuse the original ranks and fetch eligible BM25-only chunks from Chroma. Optional reranking sees only eligible text.
8. **Prompt and Response**: QA, comparison, and recommendation use freshly retrieved evidence as context. Up to three recent user messages help interpret the request. Stored assistant replies stay in the displayed transcript. Groq generates the response when there is usable evidence. The shared empty-evidence response requires no model call.

## Retrieval Design

InCite implements and evaluates three distinct retrieval configurations:

### 1. Vector Search (`RETRIEVAL_MODE="vector"`)
Dense vector search using `all-MiniLM-L6-v2` embeddings and cosine distance in Chroma. Captures semantic intent but can miss exact keyword matches.

### 2. Hybrid Retrieval (`RETRIEVAL_MODE="hybrid"`) — Default
Builds independent vector and BM25 pools of up to four times the requested result count each. Reciprocal Rank Fusion (RRF, $k=60$) ranks their union using the original rank positions. Eligible hits found only by BM25 are fetched from Chroma, and their metadata is checked against the requested chunk ID.

$$\text{RRF Score} = \sum_{m \in M} \frac{1}{k + r_m(d)}$$

Lexical search complements semantic retrieval on technical identifiers, code snippets, and exact names, while normalized RRF scores preserve citation threshold compatibility.

### 3. Hybrid + Reranker (`RETRIEVAL_MODE="hybrid_rerank"`)
Feeds up to 15 eligible RRF candidates by default into a CrossEncoder model (`cross-encoder/ms-marco-MiniLM-L-6-v2`). If reranking fails, retrieval falls back to RRF order.

## Evaluation

### Retrieval

The 18-question pilot measured whether each mode retrieved labeled chunks. Hybrid reached **89.8% Recall@5**, compared with **87.6%** for vector and **82.4%** for hybrid with reranking. On 12 questions held out at the question level, hybrid returned at least one relevant top-five chunk for **12 of 12** questions, compared with **9 of 12** for vector. Recall@5 was **91.7%** for hybrid and **70.8%** for vector. MRR@5 was **0.871** and **0.625**, respectively.

Both sets used pooled AI-assisted provisional judgments and the same three PDFs. Independent human review and generalization to new documents remain unverified. Recall@K measures the mean fraction of each question's labeled chunks found in the top K. MRR@K measures how early the first labeled match appears. The [evaluation guide](docs/retrieval-evaluation.md) and [hybrid-default decision record](docs/decisions/007-hybrid-retrieval-default.md) explain the benchmark protocol, latency caveats, and why reranking remains optional.

### Answer quality

Two answers were reviewed against fixed passages. The answerable case had **five supported claims and two partially supported claims** due to broad wording. The unsupported case acknowledged missing evidence and gave no invented figure. A partially answerable case was inconclusive after a client timeout, with no answer to grade.

Frozen replay fixes the evidence and bypasses application retrieval and citation-card rendering. Two reviewed responses cannot establish overall reliability. The [answer evaluation guide](docs/answer-evaluation.md) records the review protocol and limitations.

<details>
<summary>Earlier local benchmarks</summary>

### Historical benchmark results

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

</details>

## Running Tests

From the `incite` repository in PowerShell, use the project’s Python 3.11 virtual environment. If it has not been set up yet, create `.venv` with Python 3.11 and install `requirements.txt` and `pytest==8.3.5` into it.

```powershell
.\.venv\Scripts\python.exe -B -s scripts/run_phase1a_integration.py --unit
```

Run the PostgreSQL/Chroma integration suite with Docker Desktop’s Linux engine running on Windows.

```powershell
.\.venv\Scripts\python.exe -B -s scripts/run_phase1a_integration.py
```

If `postgres:16` is missing locally, use the integration command with `--pull` to fetch the official image. The runner starts a fresh container on a Docker-assigned loopback port, verifies its identity, and applies Alembic migrations to its empty database. It uses temporary Chroma storage, synthetic fixtures, deterministic embeddings, and a fake Groq client. It removes the container and scratch directory after pytest exits. Run this command independently of the usual `docker compose` development stack.

The UI redesign release verification passed **195 backend unit tests** and **47 PostgreSQL/Chroma integration tests**, with zero failures or skips. The final interface passed the frontend production build and mocked Chrome checks at 320, 390, 768, 1024, and 1440 px. An earlier browser journey used the actual frontend and FastAPI, temporary PostgreSQL, Chroma, and uploads, and cached MiniLM weights. It verified real PDF ingestion, embedding, retrieval, citation rendering, and deletion with a mocked backend LLM. Chroma logged a non-blocking PostHog telemetry compatibility warning. Native mobile keyboards, screen-reader interaction, and live-provider behavior were outside the release test scope. See the [release verification log](docs/engineering-log.md#ui-redesign-release-verification).

## Running the Retrieval Benchmark

Pass your own labeled JSON file with `--questions`. Each row needs `question` text, a `collection_id` UUID, and a non-empty `expected_chunks` array containing exact IDs of answer-bearing chunks from the database and Chroma store being evaluated. An optional `expected_documents` array of filenames adds document-level hit rates. Use a local test corpus and a path visible inside the app container. The checked-in `scripts/questions.json` is a template and needs labels for the target corpus.

```bash
# Compare Vector, Hybrid, and Hybrid+Reranker modes
docker compose exec app python scripts/benchmark_retrieval_chunk.py --compare --questions /app/path/to/your-labeled-questions.json

# Run specific mode
docker compose exec app python scripts/benchmark_retrieval_chunk.py --mode hybrid --questions /app/path/to/your-labeled-questions.json
```

*Note: Running retrieval benchmarks is optional for evaluation and is not required to run the web application.*

## Environment Variables

Configured in `.env` based on `.env.example`:

| Environment Variable | Description | Default |
| :--- | :--- | :--- |
| `DATABASE_URL` | PostgreSQL connection string | Set by Docker Compose for local development |
| `JWT_SECRET` | JWT secret signing key | Required |
| `JWT_ALGORITHM` | JWT signing algorithm | `HS256` |
| `JWT_EXPIRE_MINUTES` | Token expiration duration | `1440` |
| `CHROMA_PERSIST_PATH` | Local Chroma storage path | `./chroma_data` |
| `CHUNK_SIZE` | Target text chunk length in words | `1000` |
| `CHUNK_OVERLAP` | Sliding window overlap in words | `150` |
| `TOP_K` | Final retrieved chunks count | `5` |
| `MIN_CITATION_SCORE` | Minimum normalized score cutoff | `0.05` |
| `MEDIUM_CONFIDENCE_THRESHOLD` | Medium retrieval-score threshold | `0.20` |
| `HIGH_CONFIDENCE_THRESHOLD` | High retrieval-score threshold | `0.45` |
| `EMBEDDING_MODEL` | HuggingFace embedding model | `sentence-transformers/all-MiniLM-L6-v2` |
| `RETRIEVAL_MODE` | Active retrieval mode | `hybrid` (`vector` \| `hybrid` \| `hybrid_rerank`) |
| `BM25_RRF_K` | Reciprocal Rank Fusion constant $k$ | `60` |
| `RERANK_POOL_K` | Maximum eligible candidates passed to the reranker | `15` |
| `RERANKER_MODEL` | CrossEncoder model | `cross-encoder/ms-marco-MiniLM-L-6-v2` |
| `GROQ_API_KEY` | Groq API key | Required |
| `LLM_MODEL` | Primary LLM model name | `openai/gpt-oss-120b` |
| `LLM_FALLBACK_MODELS` | Comma-separated fallback models | `openai/gpt-oss-20b,qwen/qwen3.8-27b` |
| `UPLOAD_DIR` | Original PDF storage path | `./uploads` |
| `MAX_UPLOAD_SIZE_MB` | PDF upload size cap | `20` |
| `MAX_PDF_PAGES` | PDF page count cap | `800` |
| `DELETION_CLEANUP_ENABLED` | Run the physical cleanup worker | `true` |
| `ALLOWED_ORIGINS` | Comma-separated frontend origins | `http://localhost:5173` |

## Project Structure

```text
incite/
├── app/
│   ├── api/                   # FastAPI route modules
│   ├── core/                  # App configuration, DB session, LLM factory, embeddings
│   ├── models/                # SQLAlchemy database models
│   ├── repositories/          # Database data access layer
│   └── services/              # Business logic (retrieval, chat, ingestion, comparison)
├── docs/
│   ├── architecture.md        # System architecture and data flow
│   ├── design-decisions.md    # Historical design journal
│   ├── decisions/             # Architectural decision records
│   ├── screenshots/           # Synthetic redesign screenshots
│   ├── engineering-log.md     # Safety changes and verification results
│   ├── api.md                 # REST API documentation
│   └── database.md            # PostgreSQL database schema specification
├── frontend/                  # React + Vite web user interface
├── scripts/
│   ├── benchmark_retrieval_chunk.py    # Canonical chunk-level evaluation CLI
│   └── run_phase1a_integration.py       # Isolated unit and integration test runner
├── tests/                     # Unit tests and opt-in PostgreSQL/Chroma integration tests
├── docker-compose.yml         # Container orchestration definition
├── Dockerfile                 # Backend container image build definition
└── requirements.txt           # Pinned Python dependencies
```

## Visual Q&A

Visual Q&A is disabled by default. With `VISUAL_QA_ENABLED=true` and a
configured vision-capable Groq model, **Ask about figures** uses hybrid text
retrieval to locate likely PDF figures by their captions. A separately
consented message sends the selected crop, its short caption and the
question to Groq. You can choose a ready PDF and its physical page when
automatic discovery misses a figure. Open a figure citation to jump to the
cited physical page and highlight the region that was sent to the model.
The reader uses page-only navigation when it cannot verify the region
against the opened PDF. A selected page can still be ambiguous or unreadable.

The feature indexes no image embeddings and stores no rendered images.
Use synthetic or approved material for external processing.
See the [architecture guide](docs/architecture.md#text-guided-visual-qa)
for provenance, resource limits and provider disclosure.

## Known limitations

- Ingestion indexes clear bordered digital tables as labeled rows. Borderless, merged, scanned and ambiguous tables continue through ordinary extraction.

- Layout-aware extraction improves reading order for clear two-column digital pages. Ambiguous layouts retain PyMuPDF's original extraction order. Visual citation regions are outside this pass.

- PDF ingestion keeps native text and uses local English Tesseract OCR on textless scan-like pages. Docker includes the engine and English data. For source installs, put Tesseract on PATH and install its English language data. Pages with native text bypass OCR, so additional text inside images on those pages can be missed.
- Citation cards identify retrieved passages. They cannot establish claim-level support or overall answer accuracy.
- PDF preview and page jumps, chat streaming, and persisted renaming need additional API support. The [UI design guide](docs/ui-design.md) tracks those boundaries.

[Database](docs/database.md) · [Frontend setup](frontend/README.md) · [Engineering log](docs/engineering-log.md) · [Changelog](CHANGELOG.md)
