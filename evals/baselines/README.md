# Retrieval baselines — retrieval-v1

Measured 2026-11-13 on the synthetic corpus in
[`datasets/retrieval/v1`](../datasets/retrieval/v1) (8 documents, 24 queries:
8 keyword-style, 16 paraphrased) with the real ingestion pipeline and
`Retriever`, k = 5, PostgreSQL 17 + pgvector 0.8.7. Each query has exactly one
relevant chunk, so Precision@5 is capped at 0.2. Raw reports are in the
`*.json` files next to this README; regenerate them with:

```bash
cd backend
uv run python -m app.evaluation.retrieval --embedding deterministic --reranker lexical
uv sync --extra local-ml
uv run python -m app.evaluation.retrieval --embedding local --reranker local
```

## Local models — `BAAI/bge-small-en-v1.5` + `ms-marco-MiniLM-L-6-v2` cross-encoder

| Strategy | Hit@5 | Recall@5 | MRR | nDCG@5 | MRR (keyword q.) | MRR (paraphrased q.) |
|---|---|---|---|---|---|---|
| semantic | 1.000 | 1.000 | 0.910 | 0.933 | 0.917 | 0.906 |
| keyword | 0.917 | 0.917 | 0.772 | 0.809 | 1.000 | 0.658 |
| hybrid (RRF) | 1.000 | 1.000 | 0.882 | 0.912 | 1.000 | 0.823 |
| reranked | 0.958 | 0.958 | **0.917** | 0.928 | 1.000 | 0.875 |

## Deterministic — feature-hash embeddings + BM25 reranker (CI, no model download)

| Strategy | Hit@5 | Recall@5 | MRR | nDCG@5 | MRR (keyword q.) | MRR (paraphrased q.) |
|---|---|---|---|---|---|---|
| semantic | 0.792 | 0.792 | 0.667 | 0.698 | 1.000 | 0.500 |
| keyword | 0.917 | 0.917 | 0.810 | 0.837 | 1.000 | 0.716 |
| hybrid (RRF) | 0.958 | 0.958 | 0.796 | 0.836 | 1.000 | 0.694 |
| reranked | 0.958 | 0.958 | **0.822** | **0.856** | 1.000 | 0.733 |

## Reading the numbers

- **Keyword search is perfect on keyword-style queries and weakest on
  paraphrases** (MRR 0.66–0.72); a real embedding model fixes paraphrases
  (0.91).
- **Hybrid fusion never loses recall** relative to its inputs, and keeps
  keyword-query MRR at 1.0 while recovering most paraphrase quality.
- **Cross-encoder reranking gives the best MRR** with local models but pushed
  one relevant chunk out of the top 5 (Recall@5 0.958 vs 1.000) — a real
  precision/recall trade-off, reported rather than hidden.
- The corpus is small (24 queries); differences of one query are ±0.04 in
  Hit@5. These numbers demonstrate the pipeline and catch regressions; they
  are not a general benchmark.

CI gates the deterministic configuration with
[`thresholds/retrieval-v1.json`](../thresholds/retrieval-v1.json).
