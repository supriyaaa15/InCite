# Reproducing retired experiments

Use a separate checkout at the indicated revision with its documented Python environment and disposable data. Historical commands refer to that checkout. The [retrieval evaluation](../retrieval-evaluation.md), [answer evaluation](answer-evaluation.md#internal-answer-assessment), and [hybrid retrieval ADR](../decisions/007-hybrid-retrieval-default.md) preserve results and limitations.

| Experiment | Historic revision and reproduction |
|---|---|
| Corpus-aware query expansion | `3ff0b56628c8eda7557d1ed5c6d77380fcec88ae`. Run `python scripts/evaluate_query_expansion.py` against its bundled synthetic fixture, with the verified offline MiniLM snapshot and temporary Chroma and SQLite storage described in the retrieval evaluation. |
| CrossEncoder reranking | `7fc3182d5f56d431ea95a98fccccdb62b7dfae44`. Use the historical `python scripts/benchmark_retrieval_chunk.py --compare --questions <labeled-questions.json>` with the approved labeled corpus, matching indexes and historical model artifacts. Use saved rankings to inspect results without loading models. The current CLI compares vector and hybrid only. |
| Internal answer verification | `14130042817bac2db61fb0d83ad1eb96cb582b4e` contains the original 20B engine. `599885235440c60be6ac1fc9e2caefa82b7a9868` contains the revised 120B engine and the mock-only capture CLI. In the candidate checkout, run `python scripts/capture_verification_payloads.py <fresh-directory-outside-repository>` to inspect the revised contract offline. Score saved reviewed captures with the retained `scripts/score_answer_verification.py` and frozen fixture. Use the versioned fingerprint manifests to distinguish saved payloads from newly captured ones. The committed baselines are implementation references. The baseline manifest fingerprints do not all match the original engine commit, and the candidate commit differs from its capture manifest for the evidence resolver file. These references alone cannot attest to byte-for-byte reproduction. |

## Configuration transition

Installations configured with `RETRIEVAL_MODE=hybrid_rerank` need to switch to `hybrid` or `vector` before starting the current app. Remove the retired expansion, reranker, and verifier settings from local configuration. This transition requires no schema migration or reindex.
