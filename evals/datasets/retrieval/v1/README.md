# Retrieval evaluation dataset — v1

A small, deterministic corpus for measuring ORBIT's retrieval strategies
(semantic, keyword, hybrid, reranked). **The documents are synthetic**: they
were written for this evaluation, and their figures are illustrative, not
real-world claims.

- `corpus/` — 8 Markdown documents, each with 3 sections, on overlapping
  themes (AI and work, energy, agriculture, health) so that wrong answers are
  plausible distractors.
- `queries.jsonl` — 24 queries. Each query lists one or more `relevant`
  passages as `{doc, passage}`. A retrieved chunk counts as relevant when its
  text contains the passage, compared case- and whitespace-insensitively, so
  labels do not depend on chunk boundaries.
- `kind` tags each query: `keyword` (shares rare terms with the answer) or
  `semantic` (a paraphrase with little word overlap).

Metrics (`app/evaluation/retrieval.py`): Hit@K, Recall@K, Precision@K, MRR
and nDCG@K, with binary relevance, averaged over queries.
