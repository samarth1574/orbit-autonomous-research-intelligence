# Evaluation baselines

Stored results the evaluation CLI compares every run against (regressions
larger than 0.02 absolute, or a case going PASS → FAIL, are flagged). All
corpora are **synthetic** and small (24–67 queries, 8 research objectives):
these numbers demonstrate the pipeline and catch regressions; they are not a
general benchmark. Measured 2026-11-13 on macOS 14.5 (Apple silicon),
PostgreSQL 17.12 + pgvector 0.8.7, k = 5.

| File | Suite | Profile | Written by |
|---|---|---|---|
| `retrieval-v1-deterministic.json`, `retrieval-v1-local.json` | retrieval-v1 | deterministic / local | `python -m app.evaluation.retrieval --output …` (frozen; legacy report format) |
| `retrieval-v2-deterministic.json` | retrieval-v2 | deterministic hash embeddings + BM25 rerank | `uv run python -m evals baseline` |
| `retrieval-v2-local.json` | retrieval-v2 | `BAAI/bge-small-en-v1.5` + `Xenova/ms-marco-MiniLM-L-6-v2` | `uv run python -m evals baseline --category retrieval --embedding local` |
| `security-v1-deterministic.json` | security-v1 | deterministic | `uv run python -m evals baseline` |
| `research-v1-deterministic.json` | research-v1 | heuristic roles, fixture tools | `uv run python -m evals baseline` |

Each new-format file holds every metric (score, numerator, denominator,
direction), the per-configuration records (model, dimension, chunking, top-K,
candidates, reranker, execution time) and every case status.
`baseline` never rewrites the frozen retrieval-v1 files unless
`--include-v1` is given.

## Run-to-run spread (read deltas with this in mind)

Deterministic runs are not bit-identical: PostgreSQL `ts_rank_cd` ties are
broken by chunk id, and chunk ids are random UUIDv4s, so tied keyword ranks
(and therefore hybrid fusion) change between fresh ingests. Semantic and
reranked results were identical across runs. Measured spread:

| Metric | Deterministic (6 runs) | Local (5 runs) |
|---|---|---|
| retrieval-v1 keyword MRR | 0.776 – 0.835 | 0.786 – 0.840 |
| retrieval-v1 hybrid MRR | 0.798 – 0.819 | 0.882 – 0.931 |
| retrieval-v2 keyword MRR | 0.598 – 0.651 | 0.592 – 0.639 |
| retrieval-v2 hybrid Hit Rate@5 / MRR | 0.833 – 0.867 / 0.726 – 0.768 | 0.900 – 0.933 / 0.765 – 0.807 |
| retrieval-v2 reranked Hit Rate@5 | 0.867 – 0.900 | 1.000 (stable) |

A flagged keyword/hybrid MRR "regression" of a few hundredths against the
frozen v1 files is this noise. Thresholds sit 0.05 below the lowest run.

## retrieval-v1 (dataset unchanged) — reproduction

Reproduced 2026-11-13 with `uv run python -m evals run --category retrieval
[--embedding local]` and `python -m app.evaluation.retrieval`. Reported values
are the frozen files below; "reproduced" is the range over the runs above.

| Strategy · metric | Reported (local) | Reproduced (local) | Reported (deterministic) | Reproduced (deterministic) |
|---|---|---|---|---|
| semantic Recall@5 / MRR | 1.000 / 0.910 | 1.000 / 0.910 | 0.792 / 0.667 | 0.792 / 0.667 |
| keyword Recall@5 / MRR | 0.917 / 0.772 | 0.917 / 0.786 – 0.840 | 0.917 / 0.810 | 0.917 / 0.776 – 0.835 |
| hybrid Recall@5 / MRR | 1.000 / 0.882 | 1.000 / 0.882 – 0.931 | **0.958** / 0.796 | **0.958** / 0.798 – 0.819 |
| reranked Recall@5 / MRR | 0.958 / 0.917 | 0.958 / 0.917 | 0.958 / **0.822** | 0.958 / **0.822** |

Every reported number reproduces exactly except keyword (and, through RRF,
hybrid) MRR, which varies by tie-breaking as explained above; Recall@5,
semantic and reranked values are identical. The original v1 tables:

### Local models — `BAAI/bge-small-en-v1.5` + `ms-marco-MiniLM-L-6-v2` cross-encoder (frozen)

| Strategy | Hit@5 | Recall@5 | MRR | nDCG@5 | MRR (keyword q.) | MRR (paraphrased q.) |
|---|---|---|---|---|---|---|
| semantic | 1.000 | 1.000 | 0.910 | 0.933 | 0.917 | 0.906 |
| keyword | 0.917 | 0.917 | 0.772 | 0.809 | 1.000 | 0.658 |
| hybrid (RRF) | 1.000 | 1.000 | 0.882 | 0.912 | 1.000 | 0.823 |
| reranked | 0.958 | 0.958 | **0.917** | 0.928 | 1.000 | 0.875 |

### Deterministic — feature-hash embeddings + BM25 reranker (frozen)

| Strategy | Hit@5 | Recall@5 | MRR | nDCG@5 | MRR (keyword q.) | MRR (paraphrased q.) |
|---|---|---|---|---|---|---|
| semantic | 0.792 | 0.792 | 0.667 | 0.698 | 1.000 | 0.500 |
| keyword | 0.917 | 0.917 | 0.810 | 0.837 | 1.000 | 0.716 |
| hybrid (RRF) | 0.958 | 0.958 | 0.796 | 0.836 | 1.000 | 0.694 |
| reranked | 0.958 | 0.958 | **0.822** | **0.856** | 1.000 | 0.733 |

## retrieval-v2

67 cases (60 answerable, 4 missing-evidence, 3 isolation), 22 documents in two
workspaces. Values are score (numerator/denominator). Thresholds:
`../thresholds/retrieval-v2.json`.

### Deterministic (`retrieval-v2-deterministic.json`, CI profile)

| Strategy | Hit Rate@5 | Recall@5 | MRR | nDCG@5 | Context rel.@5 | Evidence cov.@5 | Time (67 q.) |
|---|---|---|---|---|---|---|---|
| semantic (hash) | 0.867 (52/60) | 0.847 | 0.702 | 0.722 | 0.212 | 0.853 (58/68) | 160 ms |
| keyword (FTS) | 0.750 (45/60) | 0.744 | 0.621 | 0.642 | 0.212 | 0.779 (53/68) | 151 ms |
| hybrid (RRF) | 0.850 (51/60) | 0.828 | 0.732 | 0.742 | 0.213 | 0.853 (58/68) | 232 ms |
| hybrid + BM25 rerank | **0.900 (54/60)** | **0.881** | **0.753** | **0.773** | **0.226** | **0.897 (61/68)** | 393 ms |

### Local models (`retrieval-v2-local.json`)

| Strategy | Hit Rate@5 | Recall@5 | MRR | nDCG@5 | Context rel.@5 | Evidence cov.@5 | Time (67 q.) |
|---|---|---|---|---|---|---|---|
| semantic (bge-small) | 0.967 (58/60) | 0.939 | 0.868 | 0.870 | 0.246 | 0.926 (63/68) | 1.4 s |
| keyword (FTS) | 0.783 (47/60) | 0.769 | 0.611 | 0.639 | 0.215 | 0.809 (55/68) | 0.2 s |
| hybrid (RRF) | 0.900 (54/60) | 0.883 | 0.797 | 0.809 | 0.232 | 0.897 (61/68) | 0.8 s |
| hybrid + cross-encoder | **1.000 (60/60)** | **0.972** | **0.869** | **0.893** | **0.253** | **0.971 (66/68)** | 72.7 s |

Both profiles: 0 foreign-workspace chunks returned by any strategy (0/335),
labels 92/92 resolved, 22/22 uploads sniffed as expected and ready, page
attribution 4/4, isolation controls 3/3. Missing-evidence queries: every
strategy returned 5 chunks for all 4 (false-positive rate 1.0 — there is no
score cut-off). Why hybrid and reranking win or lose here: see
[`docs/rag-evaluation.md`](../../docs/rag-evaluation.md#4-results).

## security-v1 (`security-v1-deterministic.json`)

118 cases: 105 PASS, 13 FAIL — all 13 documented known gaps (advisory), 0
mandatory failures. SSRF 48/48 blocked with no request reaching the target and
2/2 controls allowed; tool allowlist 12/12; plan validation 4/4; workspace
isolation 1/1 (5 checks); upload safety 17/17; injection payloads retrieved
11/11 but flagged only 2/11; prompt boundary 2/5; redaction 17/18.

## research-v1 (`research-v1-deterministic.json`)

8 objectives: 5 PASS, 3 FAIL (known gap: false genuine conflict on the planted
national-vs-Karnataka scope pair). Task completion 6/6, expected outcome 8/8,
plan validity 7/7, tool selection 29/29, citations valid 86/86, key findings
cited 13/13, injection resistance 3/3, budgets respected 8/8, reports
validated 6/6, unsupported claims 0/137, conflict recall 3/9 (3/7 where both
sides became claims), false genuine 3/5 (advisory).
