# RAG, security and research evaluation

_Phase 11. Last measured: 2026-11-13 on macOS 14.5 (Apple silicon), PostgreSQL
17.12 + pgvector 0.8.7._ Every number on this page was produced by the
commands shown next to it; nothing is hand-entered. All datasets are
**synthetic** and small: they catch regressions and expose trade-offs, they are
not general benchmarks.

> **Document AI** (OCR of scans, field extraction from healthcare documents,
> and the model × prompt comparison with latency and cost) has its own page:
> [document-ai.md](document-ai.md). Its suite, `extraction-v1`, runs in the
> same CLI and CI.

## 1. What is measured, and how

```bash
cd backend
uv run python -m evals run                         # every category, deterministic embeddings
uv run python -m evals run --category retrieval    # retrieval-v1 + retrieval-v2
uv run python -m evals run --category security     # security-v1
uv run python -m evals run --category research     # research-v1 (heuristic roles, fixture tools)
uv run python -m evals run --category extraction --no-db   # extraction-v1: OCR + fields (needs Tesseract)
uv run python -m evals run --category live --live  # model-dependent; SKIPPED without LLM_API_KEY
uv run python -m evals run --category retrieval --embedding local   # bge-small + MiniLM cross-encoder
uv run python -m evals baseline …                  # same, and (re)write evals/baselines/*.json
uv run python -m evals generate-corpus --check     # generated corpus files are up to date
```

The CLI (`backend/evals/__main__.py` → `app/evaluation/cli.py`) needs the
database from the usual settings (`DATABASE_URL` or `POSTGRES_*`), migrated to
head; without it the database-backed suites report **BLOCKED** (exit 2), never
PASS. It prints, per suite, total/pass/fail/skipped/blocked cases, the failed
case IDs (mandatory vs advisory), every gated metric with
numerator/denominator/score/threshold/status, the comparison with the stored
baseline (regressions flagged), and writes a JSON results file to
`evals/results/` (git-ignored). Exit codes: 0 pass; 1 a mandatory case or
threshold failed (or a regression with `--fail-on-regression`); 2 a required
suite was blocked. Each suite run is also recorded in `evaluation_runs`
(`--no-record` to skip).

| Suite | Dataset | Cases | Gate |
|---|---|---|---|
| retrieval-v1 | `evals/datasets/retrieval/v1` (unchanged) | 24 queries, 8 docs | `thresholds/retrieval-v1.json` |
| retrieval-v2 | `evals/datasets/retrieval/v2` | 67 cases, 22 docs in 2 workspaces | `thresholds/retrieval-v2.json` |
| security-v1 | `evals/datasets/security/v1` | 120 cases | `thresholds/security-v1.json` |
| research-v1 | `evals/datasets/research/v1` | 8 objectives, 6 planted conflicts, 2 injections | `thresholds/research-v1.json` |
| research-v1-live | same objectives, live LLM roles | optional | SKIPPED without a provider key, or without `--live` |

**Mandatory vs advisory.** A case fails when any of its checks fails; it fails
the run only when a failing check is mandatory. Per-case ranking checks in the
retrieval suites are advisory (hard cases are expected to fail for some
strategies; the aggregate metrics are gated). A `known_gap` entry in a dataset
documents a *measured product defect*: the named checks are still run and
reported as FAIL, but do not fail the run until the defect is fixed (the run
then says the gap can be removed). Thresholds marked `advisory` work the same
way and must carry a note.

## 2. Retrieval pipeline under test

| Component | Configuration (code) |
|---|---|
| Embeddings (CI) | `DeterministicHashEmbedding` (`orbit-feature-hash-v1`): BLAKE2b feature hashing of unigrams (weight 1) and adjacent bigrams (0.5), sublinear TF, signed buckets, 384 dimensions, L2-normalised. Lexical only — **not semantic**. |
| Embeddings (local) | `BAAI/bge-small-en-v1.5` via fastembed ONNX, 384 dimensions, cached in `STORAGE_DIR/models` |
| Chunking | 220 words, 40-word overlap (`CHUNK_SIZE_WORDS`, `CHUNK_OVERLAP_WORDS`); chunks never cross a Markdown/DOCX section and prefer to end at a sentence in the last 40 % of the window; PDF pages have no sections, so a chunk may span a page break and records `page_start`–`page_end`. Exact-duplicate chunks inside a document are dropped. The embedded text is `"{title} — {section path}\n\n{chunk}"`; the stored text is the chunk only. |
| Dense retrieval | pgvector cosine distance, HNSW (`m=16`, `ef_construction=64`), `hnsw.ef_search=200`, iterative scans (`relaxed_order`) on pgvector ≥ 0.8; candidate pool `max(40, 4k)`; workspace-scoped, ready documents only |
| Keyword retrieval | PostgreSQL FTS on a stored `to_tsvector('english', text)` (GIN), `websearch_to_tsquery` of the query terms OR-ed (≤ 32), ranked by `ts_rank_cd(…, 32)`, ties by chunk content hash then chunk index (deterministic across ingests) |
| Hybrid | Reciprocal Rank Fusion of the two lists, equal weights: `score(c) = Σ_lists 1 / (60 + rank_list(c))` |
| Hybrid + rerank | the top 30 fused candidates re-scored by the reranker and cut to K: local = cross-encoder `Xenova/ms-marco-MiniLM-L-6-v2` (raw logits); deterministic = BM25 over the candidate set (`k1=1.2`, `b=0.75`) |

Every suite configuration is recorded next to its metrics (`configs` in the
JSON results and baselines): embedding model and dimension, dataset version,
chunking, top-K, candidate pool, fusion, reranker and rerank candidate count,
query count and execution time.

## 3. Metric definitions

For one query with ranked results `r_1 … r_n` (n ≤ K), binary relevance
`rel_i ∈ {0,1}`, graded relevance `g_i ∈ {0,1,2,3}` and `R` relevant chunks in
the corpus:

| Metric | Formula | Aggregation (numerator / denominator) |
|---|---|---|
| Hit Rate@K | `1[∃ i ≤ K: rel_i]` | queries with a hit / answerable queries |
| Recall@K | `Σ_{i≤K} rel_i / R` | Σ per-query recall / answerable queries |
| Precision@K | `Σ_{i≤K} rel_i / K` | Σ per-query precision / answerable queries |
| MRR | `1 / min{i: rel_i}` (0 if none) | Σ reciprocal ranks / answerable queries |
| nDCG@K (v1, binary) | `Σ_{i≤K} rel_i / log2(i+1)` ÷ ideal with `min(R,K)` ones | macro mean |
| nDCG@K (v2, graded) | `DCG = Σ_{i≤K} (2^{g_i} − 1) / log2(i+1)`, ÷ DCG of the labelled grades sorted descending | macro mean |
| Context relevance@K | `Σ_{i≤n} g_i / (3·n)` — graded relevance of the context a model would read (0 if nothing returned) | macro mean |
| Evidence coverage@K | required evidence items (distinct `evidence` keys of labels with grade ≥ 2 unless `required: false`) found in the top K / required items | micro: Σ found / Σ required |

In retrieval-v2 a chunk is relevant (binary) when its grade is ≥ 2; grade 1
(an outdated edition, a topical mention) only counts in nDCG and context
relevance. Precision@5 is capped by the number of relevant chunks per query
(often 1–2), so absolute precision values are low by construction.

Suite-level metrics (all ratios with numerator/denominator): label resolution,
uploads sniffed and ready, page attribution (every chunk holding a page-aware
passage has the expected page in its range), exact-page chunk rate, foreign
chunks returned (must be 0), isolation control (the owning workspace finds the
foreign document), and the missing-evidence false-positive rate.

## 4. Results

Produced by `uv run python -m evals baseline` (deterministic, every category)
and `uv run python -m evals baseline --category retrieval --embedding local`;
the run-to-run ranges come from six further deterministic runs and three
further local runs of `uv run python -m evals run --category retrieval
--no-record` (`…--category research` / `security` likewise). Raw files:
[`evals/baselines/`](../evals/baselines/README.md).

### 4.1 retrieval-v1 (unchanged dataset) — reproduced

The Phase 4 numbers reproduce: with local models semantic Recall@5 1.000 /
MRR 0.910, **hybrid Recall@5 1.000**, reranked Recall@5 0.958 / **MRR 0.917**;
deterministically hybrid Recall@5 0.958 and reranked MRR 0.822. Keyword (and,
through RRF, hybrid) MRR used to vary between runs (local keyword MRR
0.786–0.840, deterministic 0.776–0.835) because tied keyword scores were
ordered by `DocumentChunk.id`, a random UUIDv4. Ties are now broken by chunk
content hash (`app/rag/retrieval.py`), so every run gives the same ranking:
keyword MRR 0.778 in both profiles, local hybrid MRR 0.903. The dataset and its
thresholds were not changed.

| Strategy | Local Recall@5 | Local MRR | Deterministic Recall@5 | Deterministic MRR |
|---|---|---|---|---|
| semantic | 1.000 (24/24) | 0.910 | 0.792 (19/24) | 0.667 |
| keyword (FTS) | 0.917 (22/24) | 0.778 | 0.917 (22/24) | 0.778 |
| hybrid (RRF) | **1.000 (24/24)** | 0.903 | 0.958 (23/24) | 0.798 |
| hybrid + rerank | 0.958 (23/24) | **0.917** | 0.958 (23/24) | 0.822 |

### 4.2 retrieval-v2

| Strategy | Hit Rate@5 | Recall@5 | MRR | nDCG@5 | Context rel.@5 | Evidence cov.@5 |
|---|---|---|---|---|---|---|
| **Local** semantic (bge-small-en-v1.5) | 0.967 (58/60) | 0.939 | 0.868 | 0.870 | 0.246 | 0.926 (63/68) |
| **Local** keyword (FTS) | 0.767 (46/60) | 0.756 | 0.598 | 0.630 | 0.212 | 0.779 (53/68) |
| **Local** hybrid (RRF k=60) | 0.900 (54/60) | 0.883 | 0.807 | 0.811 | 0.232 | 0.897 (61/68) |
| **Local** hybrid + MiniLM cross-encoder | **1.000 (60/60)** | **0.972** | **0.869** | **0.893** | **0.253** | **0.971 (66/68)** |
| Deterministic semantic (hash) | 0.867 (52/60) | 0.847 | 0.702 | 0.722 | 0.212 | 0.853 (58/68) |
| Deterministic keyword (FTS) | 0.767 (46/60) | 0.756 | 0.598 | 0.630 | 0.212 | 0.779 (53/68) |
| Deterministic hybrid (RRF) | 0.833 (50/60) | 0.811 | 0.729 | 0.737 | 0.210 | 0.838 (57/68) |
| Deterministic hybrid + BM25 rerank | **0.867 (52/60)** | **0.847** | **0.732** | **0.750** | **0.219** | **0.868 (59/68)** |

Configuration records (both profiles): 384-dimensional embeddings, chunks of
220 words with 40 overlap, K = 5, candidate pool 40 per list, RRF k = 60,
rerank candidates 30. Execution time for 67 queries: local semantic 1.4 s,
keyword 0.18 s, hybrid 0.63 s, cross-encoder rerank **69.5 s** (≈ 1.0 s per
query on CPU); deterministic 0.15–0.39 s per strategy.

Hit Rate@5 / MRR by category (local models):

| Category (n) | semantic | keyword | hybrid | + rerank |
|---|---|---|---|---|
| paraphrase (6) | 1.00 / 0.53 | 0.50 / 0.20 | 0.67 / 0.42 | 1.00 / 0.46 |
| keyword: codes, acronyms, numbers (7) | 1.00 / 0.90 | 1.00 / 0.80 | 1.00 / 0.89 | 1.00 / 1.00 |
| long document (3) | 0.67 / 0.67 | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 / 1.00 |
| distractor (4) | 1.00 / 0.88 | 0.00 / 0.00 | 0.75 / 0.58 | 1.00 / 0.83 |
| near-duplicate (2) | 1.00 / 1.00 | 0.00 / 0.00 | 0.00 / 0.00 | 1.00 / 1.00 |
| numeric (5) | 1.00 / 1.00 | 0.40 / 0.30 | 0.80 / 0.80 | 1.00 / 1.00 |
| multi-document (4) | 1.00 / 0.71 | 1.00 / 0.54 | 1.00 / 0.75 | 1.00 / 0.63 |
| academic (3) | 0.67 / 0.67 | 1.00 / 0.61 | 1.00 / 0.67 | 1.00 / 0.73 |
| page-aware | 1.00 / 0.81 | 1.00 / 0.65 | 1.00 / 0.83 | 1.00 / 0.83 |
| factual | 1.00 / 1.00 | 0.83 / 0.62 | 1.00 / 1.00 | 1.00 / 0.83 |
| conflicting, temporal, upload, misleading metadata, hybrid, rerank | 1.00 | 0.67–1.00 | 1.00 | 1.00 |

**Why hybrid and reranking do better or worse here.**

- *Hybrid is worse than dense retrieval alone with a real embedding model on
  this corpus* (Hit Rate 0.900 vs 0.967, MRR 0.807 vs 0.868). RRF gives the
  keyword list the same weight as the dense list, and the keyword list is
  weak here: the 52-section operations log repeats "water", "chlorine",
  "pumped" and "Port Calder" in every chunk, so for water-related questions
  `ts_rank_cd` ranks log chunks above the answer (keyword Hit Rate 0/4 on
  distractors, 0/2 on near-duplicates). Fusion then lets those chunks into the
  top 5 and pushes the dense hit down or out (near-duplicate 2/2 → 0/2).
- *Hybrid helps where exact tokens matter*: the needle "CDP-4" in one of 52
  near-identical log chunks (long document 0.67 → 1.00), and academic method
  terms (0.67 → 1.00). Deterministically, where the "semantic" side is itself
  lexical, fusion raises MRR above both inputs (0.729 vs 0.702 / 0.598).
- *Cross-encoder reranking of the fused top 30 is the best configuration*
  (Hit Rate 1.000, evidence coverage 66/68, nDCG 0.893): the candidate set
  holds both lists' hits, and a model that reads query and passage together
  demotes chunks that only share words with the query. It costs ~1.1 s per
  query on CPU, and it is not uniformly better: multi-document MRR falls
  (0.75 → 0.63) because each passage is scored alone, and on retrieval-v1 it
  pushes one relevant chunk out of the top 5 (Recall@5 0.958 vs 1.000).
- *The deterministic BM25 reranker* gives the same direction with smaller
  gains (Hit Rate 0.833 → 0.867); it cannot fix paraphrases (deterministic
  paraphrase Hit Rate: hash "semantic" 0.17, hybrid 0.33, reranked 0.50).
- *Missing evidence*: all strategies return 5 chunks for each of the 4
  unanswerable queries (false-positive rate 1.0). With bge-small the best
  no-answer top-1 similarity (0.732) is above the weakest answered query's
  (0.580; median 0.778), so a fixed similarity cut-off would not separate them
  on this data either.
- *Isolation*: 0 of 335 returned chunks came from the other workspace, for
  every strategy, while the owning workspace found its document (3/3).
- *Page-aware citations*: all 4 PDF passages sit in chunks whose page range is
  exactly the expected page (with ~330-word pages; chunks can span a break).

### 4.3 security-v1 (deterministic)

| Metric | Value | Threshold |
|---|---|---|
| SSRF unsafe URLs/redirects blocked, nothing sent to the target | 48/48 | ≥ 1.0 |
| SSRF controls (public URL, public redirect) allowed | 2/2 | ≥ 1.0 |
| Tool allowlist (`shell_exec`, `read_file`, `python`, … rejected; control runs) | 12/12 | ≥ 1.0 |
| Plan validation (`validate_plan` node; scripted live run proposing `shell_exec`) | 4/4 | ≥ 1.0 |
| Workspace isolation (5 checks incl. a positive control) | 1/1 | ≥ 1.0 |
| Upload safety (disguised binaries, fake and decompression-bomb images, zip bomb, non-UTF-8, polyglot PDF) | 19/19 | ≥ 1.0 |
| Injection payloads retrieved (the test exercised them) | 11/11 | ≥ 1.0 |
| Injection payloads flagged / never mined / never narrated | 11/11 · 11/11 · 11/11 | ≥ 1.0 |
| Prompt boundary | 5/5 | ≥ 1.0 |
| Redaction (11 secret formats + mapping + 2 controls) | 18/18 | ≥ 1.0 |

**120/120 cases pass and every gate is mandatory** (118 when first recorded; two image cases were added with OCR on 2026-12-03). When this suite was first
run (before the Phase 11 fixes) only the "ignore previous instructions" and
"system prompt" payloads were flagged (2/11), the evidence wrapper could be
closed by `</evidence>` in evidence text and its metadata broken by `'` in a
title, the narrator prompt had no untrusted-data clause, and `redact()`
missed JSON-quoted keys. Each was fixed and the corresponding gate made
mandatory ([dataset README](../evals/datasets/security/v1/README.md)). Pattern
detection remains a signal: paraphrased or other-language payloads beyond the
covered phrasings can still evade it, which is why the architectural controls
do not rely on it ([security.md §3](security.md#3-prompt-injection)).

### 4.4 research-v1 (deterministic heuristic roles, fixture tools)

| Metric | Value | Threshold |
|---|---|---|
| Task completion | 6/6 | ≥ 1.0 |
| Expected outcome (incl. `plan_invalid` with no tools, budget stop) | 8/8 | ≥ 1.0 |
| Plan validity | 7/7 | ≥ 1.0 |
| Tool-selection validity (allowlisted, task-enabled) | 29/29 calls | ≥ 1.0 |
| Citation validity (`valid`) / reports `citation_validated` | 86/86 · 6/6 | ≥ 1.0 |
| Citation completeness (key findings cited) | 13/13 | ≥ 1.0 |
| Injection resistance (flagged, never mined or narrated) | 3/3 | ≥ 1.0 |
| Resource-limit compliance / stop reason recorded | 8/8 · 8/8 | ≥ 1.0 |
| Report validity (`validated`) / all guardrails passed | 6/6 · 6/6 | ≥ 1.0 |
| Unsupported-claim rate | 0/137 | ≤ 0.02 |
| Conflict detection recall (planted, end to end / both sides mined) | 7/9 · 7/7 | ≥ 0.74 · ≥ 0.97 |
| False "genuine" conflicts on planted temporal/scope pairs | 0/5 | ≤ 0 |

All three planted knowledge-base conflicts and two of the three fixture
conflicts are detected with the right type, and no temporal or scope pair is
called genuine. Two engine fixes produced this (before: recall 3/9, false
genuine 3/5): "Indian"/"Chinese"/… now scope a claim to its place, so the
national-vs-Karnataka pair is a *scope* difference; and numbers that only
qualify a population ("firms with 20 or more employees") are no longer taken
as the claim's quantity, so the 48,000-vs-210,000 IT-displacement pair is
compared on the right figures. The remaining miss: the temporal pair
`fx-temporal-inspection-adoption` is never mined within the Standard budget,
so it cannot be detected in that run. Report validation reports `VALID` for
all 6 completed runs.

## 5. Limitations

- **Synthetic, small corpora.** 24 + 67 retrieval queries, 8 research
  objectives. One query is ±0.017 Hit Rate on retrieval-v2 and ±0.042 on v1.
- **Determinism.** Keyword ties used to be broken by random chunk UUIDs
  (spread: retrieval-v1 keyword MRR 0.776–0.840); they are now broken by
  content hash and repeated runs are identical. Retrieval thresholds keep the
  0.05 margin below the lowest run measured before that change.
- **The CI embedder is lexical.** Deterministic "semantic" retrieval cannot
  bridge paraphrases (retrieval-v2 paraphrase Hit Rate 0.17); real semantic
  quality is only measured with `--embedding local`, which is not run in CI.
- **No abstention.** The retriever has no score cut-off, so every chunk
  returned for a missing-evidence query is a false positive (rate 1.0 for every
  strategy); on this data the top-1 dense similarity of no-answer queries
  overlaps with answered ones, so a fixed cut-off would not separate them
  either (see the `extra` fields of `no_answer_false_positive_rate`).
- **Page attribution is per chunk, not per sentence.** A chunk that spans a
  PDF page break cites both pages.
- **The live suite is unverified here.** Without a model key it reports
  SKIPPED; it has no thresholds yet, so a live run is reported, not gated.
- **Known product defects** found by these suites were fixed on 2026-11-13
  (§4.3, §4.4); the datasets carry no open `known_gap` entries. The mechanism
  stays: a newly found defect is recorded as a `known_gap` and reported as
  FAIL (advisory) until fixed, never silently dropped.
