# 0006 — Embeddings in pgvector with one configured dimension

- **Status:** Accepted
- **Date:** 2026-11-13

## Context

ORBIT needs semantic retrieval over uploaded documents, scoped by workspace
and combined with keyword search. The brief requires pgvector in PostgreSQL,
the same architecture locally and in production, hybrid retrieval (dense +
PostgreSQL full-text search + Reciprocal Rank Fusion, optional reranking) and
full traceability from chunk to document, workspace and source.

## Decision

- Embeddings live in `document_chunks.embedding` as a pgvector `vector(N)`
  column in the primary database.
- **One dimension per deployment:** `N` is `EMBEDDING_DIMENSIONS`, fixed by
  the migration that creates the column. The application validates at
  startup that the configured embedding provider produces vectors of that
  dimension and refuses to start otherwise.
- Each chunk records `embedding_model` and `embedding_dimensions`, so mixed
  or stale embeddings are detectable.
- **Changing the embedding model** is an explicit operation: a migration (if
  the dimension changes) plus a re-embed job per document. Queries only
  compare vectors produced by the active model.
- **Index:** HNSW with cosine distance (`vector_cosine_ops`). Exact search
  is acceptable in tests with small fixtures.
- **Hybrid retrieval:** a generated `tsvector` column with a GIN index for
  keyword search; dense and keyword result lists are fused with Reciprocal
  Rank Fusion; an optional reranker reorders the fused top-k.
- Every vector and keyword query includes the workspace predicate in SQL
  ([0005](0005-workspace-isolation.md)).
- The deterministic embedding provider produces vectors of the configured
  dimension so tests and the demo run without credentials.

## Consequences

Positive:

- One database for vectors, metadata and ownership — joins, transactions and
  workspace filters work natively; no sync between stores.
- Identical setup locally (Docker image with pgvector) and in production.

Negative:

- Switching to a model with a different dimension requires a migration and
  a full re-embed.
- pgvector's approximate indexes trade recall for speed; recall must be
  measured in the retrieval evaluation (Phase 4), not assumed.
- Large corpora would eventually favour a dedicated vector engine; ORBIT's
  per-workspace scale does not.

## Alternatives considered

- **Dedicated vector database (Qdrant, Pinecone, Weaviate):** strong ANN
  features, but a second store to secure and keep consistent with ownership
  data, and the brief prefers pgvector.
- **FAISS or other local index files:** machine-specific, not shared across
  processes, and easy to leak across workspaces. Rejected by the brief.
- **Per-row variable dimensions:** pgvector indexes require a fixed
  dimension; mixing models in one column would make similarity meaningless.

## Implementation notes (Phase 4, 2026-11-13)

- **Dimension is 384**, not the 1536 first sketched in the database design:
  the default embedding model is the local `BAAI/bge-small-en-v1.5` (via
  fastembed, ONNX, no API key), so semantic retrieval and its evaluation are
  real without paid credentials. OpenAI `text-embedding-3-*` models can still
  be used at 384 dimensions via the `dimensions` parameter. The app refuses to
  start if `EMBEDDING_DIMENSIONS` differs from the column.
- **Contextual chunk headers:** each chunk is embedded as
  `"{document title} — {section path}\n\n{chunk text}"`; the stored text stays
  exactly as extracted.
- **HNSW tuning:** retrieval sets `hnsw.ef_search = 200` per transaction and,
  on pgvector ≥ 0.8, `hnsw.iterative_scan = relaxed_order`, so the workspace
  filter cannot starve results.
- **Measured quality:** see `evals/baselines/README.md`.
