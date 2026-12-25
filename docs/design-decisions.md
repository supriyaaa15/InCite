# Design decisions

## Current decisions

- [ADR 001 — PostgreSQL eligibility and chat history](decisions/001-postgresql-document-eligibility.md).
  PostgreSQL verifies ready documents in the authorized collection, excludes
  pending deletions, and supplies citation filenames. Prompts use fresh
  evidence and recent user messages. Earlier assistant replies remain in the
  stored transcript.
- [ADR 002 — Deletion and recovery](decisions/002-reliable-deletion-lifecycle.md).
  PostgreSQL records deletion intent before active views and retrieval exclude
  the target. A worker retries cleanup after failures or restarts. The supported
  deployment uses one application process per embedded Chroma store.
- [ADR 003 — Dependency cleanup](decisions/003-remove-unused-ai-dependencies.md),
  [ADR 005 — Native Groq](decisions/005-native-groq-provider.md), and
  [ADR 006 — LangChain Core removal](decisions/006-remove-langchain-core.md).
  The earlier Gemini-to-Groq migration used ChatGroq. The current provider calls
  the Groq SDK directly, and retrieval uses the local `RetrievedChunk` type and a
  cached SentenceTransformer.
- [ADR 004 — Native Chroma retrieval](decisions/004-native-chroma-vector-retrieval.md).
  Hybrid is the default. It fuses independent vector and BM25 pools and
  fetches eligible BM25-only hits. Vector-only search is available as a baseline. See the [current retrieval flow](architecture.md#ingestion-and-retrieval).

See the [historical design journal](archive/design-journal.md) for early tradeoffs and incidents.
