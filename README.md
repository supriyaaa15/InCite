# InCite

InCite is a multimodal Retrieval-Augmented Generation (RAG) workspace for research across PDF collections. Ask questions, compare documents, and analyze charts and diagrams using retrieved text and visual evidence, with citations linked to the original source pages.

![InCite workspace showing a 4 mg/L nitrate exceedance, with a chart citation and the permit passage in the Sources panel](docs/screenshots/mixed-evidence-workspace.webp)

*Mixed-evidence answer from the fictional North Basin collection.*

**Screenshot gallery** · [Automatic figure discovery](docs/screenshots/automatic-figure-discovery.webp) · [Highlighted PDF citation](docs/screenshots/interactive-citation-workspace.webp)

## What it does

- **Hybrid retrieval** combines BM25 and MiniLM semantic search across PDFs, with separate rankings for passages and figures.
- **Source-grounded answers** use retrieved passages to answer questions, compare documents, and recommend further reading.
- **Multimodal Q&A** finds figures across a collection and combines text with up to two original PDF crops in one consented Groq request.
- **PDF processing** extracts native text, applies selective English OCR, and handles clear two-column layouts and simple bordered tables.
- **Interactive PDF reader** opens cited pages and highlights figure crops that match the original PDF.
- **Research workspace** organizes private PDF collections, document processing status, and saved conversations.

## How it works

![InCite architecture showing PDF ingestion, separate passage and figure indexes, independent hybrid searches, and Groq text and mixed-evidence answers with citations](docs/architecture-overview.svg)

PostgreSQL tracks document eligibility, saves conversations, and records the evidence supplied with each supported visual answer. ChromaDB keeps separate indexes for text passages and figure descriptions. The reader uses the original PDFs to open cited pages and highlight figure regions. [Detailed architecture](docs/architecture.md) · [Figure catalog and provenance](docs/figure-catalog.md)

**Stack** · React, Vite, PDF.js · Python 3.11, FastAPI, PostgreSQL 16 · PyMuPDF, Tesseract, MiniLM, ChromaDB, BM25 · Groq, Docker Compose

## Three engineering decisions

**Hybrid search.** Evaluated vector search, hybrid retrieval and cross-encoder reranking. Selected BM25 and semantic search with Reciprocal Rank Fusion (RRF) based on retrieval quality and latency trade-offs. [Retrieval evaluation](docs/retrieval-evaluation.md)

**Durable deletion.** Removing a document spans several stores. PostgreSQL excludes it from new retrieval immediately, and a worker retries unfinished cleanup after restart. [Deletion design](docs/decisions/002-reliable-deletion-lifecycle.md)

**Text-guided figure discovery.** A separate figure catalog enables visual retrieval even when the relevant page is missed by passage search. Reusing MiniLM for captions, headings, and labels avoids an additional vision embedding model. Figure crops are rendered on demand. [Figure catalog design](docs/figure-catalog.md)

## Run locally

Use Git, Docker with Compose v2, and Node.js 22.13+ (or 24) with npm. In a fresh clone, copy `.env.example` to `.env` and set a long random `JWT_SECRET` and a `GROQ_API_KEY` for generation. In PowerShell, use `Copy-Item .env.example .env` in place of `cp`.

```bash
git clone https://github.com/supriyaaa15/InCite.git
cd InCite
cp .env.example .env
```

From the repository root, build the backend and provision the external MiniLM volume once. Provisioning downloads and verifies the pinned public model. The app reads it offline. See the [Docker guide](docs/docker-engineering-guide.md#6-pinning-and-provisioning-ml-models-offline) if using an existing snapshot. For an existing installation, follow the [upgrade procedure](docs/architecture.md#deployment).

```bash
docker compose -p incite build app
docker volume create incite_embedding_models
docker run --rm --mount type=volume,source=incite_embedding_models,target=/opt/incite/models --entrypoint python incite-app -m app.core.embedding_snapshot
docker compose -p incite up -d --wait db
docker compose -p incite run --rm --no-deps app alembic upgrade head
docker compose -p incite up -d app
curl -f http://localhost:8000/health
```

In a second terminal, start Vite and open [localhost:5173](http://localhost:5173). Use `curl.exe` for the health check in Windows PowerShell. The frontend uses `http://localhost:8000` by default. For figure questions, set `VISUAL_QA_ENABLED=true` in the backend environment before starting the app.

```bash
cd frontend
npm ci
npm run dev
```

Existing collections can be indexed during a [figure catalog backfill](docs/figure-catalog.md#backfill-and-deletion).

## Known limits

- **Figure discovery** depends on phrasing and searchable labels or captions. Choose the PDF and physical page when automatic selection misses.
- **PDF extraction** can fall back to ordinary text extraction for complex layouts and tables. OCR targets printed English.
- **LLM answers** vary in accuracy and completeness. A comparison can assign correct values to the wrong figures. Use citations to inspect the source evidence.

Experimental [query expansion](docs/architecture.md#experimental-corpus-aware-query-expansion), [reranking](docs/architecture.md#ingestion-and-retrieval), and [answer verification](docs/architecture.md#generation-and-history) are off by default.

[Full architecture](docs/architecture.md) · [Retrieval evaluation](docs/retrieval-evaluation.md) · [Answer evaluation](docs/answer-evaluation.md) · [Engineering log](docs/engineering-log.md) · [Changelog](CHANGELOG.md)
