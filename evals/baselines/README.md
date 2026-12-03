# Evaluation baselines

Stored results the evaluation CLI compares every run against (regressions
larger than 0.02 absolute, or a case going PASS → FAIL, are flagged). All
corpora are **synthetic** and small (24–67 queries, 8 research objectives):
these numbers demonstrate the pipeline and catch regressions; they are not a
general benchmark. Measured 2026-11-13 on macOS 14.5 (Apple silicon),
PostgreSQL 17.12 + pgvector 0.8.7, k = 5.

| File | Suite | Profile | Written by |
|---|---|---|---|
| `retrieval-v1-deterministic.json`, `retrieval-v1-local.json` | retrieval-v1 | deterministic / local | `uv run python -m evals baseline [--embedding local] --include-v1` (re-recorded 2026-11-13) |
| `retrieval-v2-deterministic.json` | retrieval-v2 | deterministic hash embeddings + BM25 rerank | `uv run python -m evals baseline` |
| `retrieval-v2-local.json` | retrieval-v2 | `BAAI/bge-small-en-v1.5` + `Xenova/ms-marco-MiniLM-L-6-v2` | `uv run python -m evals baseline --category retrieval --embedding local` |
| `security-v1-deterministic.json` | security-v1 | deterministic | `uv run python -m evals baseline` |
| `research-v1-deterministic.json` | research-v1 | heuristic roles, fixture tools | `uv run python -m evals baseline` |
| `extraction-v1-tesseract.json` | extraction-v1 | Tesseract 5.5.5 (`--psm 4`, 3×3 median) + rules extractor | `uv run python -m evals baseline --category extraction --no-db` (re-recorded 2026-12-03 with the NPI check digit and routing metrics) |

Each new-format file holds every metric (score, numerator, denominator,
direction), the per-configuration records (model, dimension, chunking, top-K,
candidates, reranker, execution time) and every case status.
`baseline` never rewrites the frozen retrieval-v1 files unless
`--include-v1` is given.

## Re-recorded 2026-11-13 (after Phase 11 fixes)

All six baselines were rewritten with `uv run python -m evals baseline
--include-v1` (deterministic) and `… --category retrieval --embedding local
--include-v1`, after two engine changes that affect them:

- **Keyword ties are now broken by chunk content hash** instead of the random
  chunk UUID, so keyword and hybrid rankings are identical across fresh
  ingests (previously keyword MRR on retrieval-v1 varied 0.776–0.840 between
  runs). Three consecutive runs now give the same values.
- Conflict detection, injection flagging, Markdown parsing and redaction were
  fixed (see the security and research sections below).

The retrieval-v1 dataset is unchanged. The numbers first reported for it in
Phase 4 (local: hybrid Recall@5 1.000, reranked MRR 0.917) still hold.

## retrieval-v1 — 8 documents, 24 queries, k = 5

| Strategy | Local Recall@5 | Local MRR | Local nDCG@5 | Deterministic Recall@5 | Deterministic MRR | Deterministic nDCG@5 |
|---|---|---|---|---|---|---|
| semantic | 1.000 (24/24) | 0.910 | 0.933 | 0.792 (19/24) | 0.667 | 0.698 |
| keyword (FTS) | 0.917 (22/24) | 0.778 | 0.814 | 0.917 (22/24) | 0.778 | 0.814 |
| hybrid (RRF) | **1.000 (24/24)** | 0.903 | 0.928 | 0.958 (23/24) | 0.798 | 0.837 |
| hybrid + rerank | 0.958 (23/24) | **0.917** | 0.928 | 0.958 (23/24) | 0.822 | 0.856 |

Local = `BAAI/bge-small-en-v1.5` embeddings + `ms-marco-MiniLM-L-6-v2`
cross-encoder; deterministic = feature-hash embeddings + BM25 reranker (the CI
profile). Keyword retrieval does not use embeddings, so it is identical in both.

## retrieval-v2 — 22 documents, 67 cases (60 with relevant evidence), k = 5

| Strategy | Hit Rate@5 | Recall@5 | MRR | nDCG@5 | Context rel.@5 | Evidence cov.@5 |
|---|---|---|---|---|---|---|
| **Local** semantic | 0.967 (58/60) | 0.939 | 0.868 | 0.870 | 0.246 | 0.926 (63/68) |
| Local keyword | 0.767 (46/60) | 0.756 | 0.598 | 0.630 | 0.212 | 0.779 (53/68) |
| Local hybrid (RRF) | 0.900 (54/60) | 0.883 | 0.807 | 0.811 | 0.232 | 0.897 (61/68) |
| Local hybrid + cross-encoder | **1.000 (60/60)** | **0.972** | **0.869** | **0.893** | **0.253** | **0.971 (66/68)** |
| **Deterministic** semantic | 0.867 (52/60) | 0.847 | 0.702 | 0.722 | 0.212 | 0.853 (58/68) |
| Deterministic keyword | 0.767 (46/60) | 0.756 | 0.598 | 0.630 | 0.212 | 0.779 (53/68) |
| Deterministic hybrid (RRF) | 0.833 (50/60) | 0.811 | 0.729 | 0.737 | 0.210 | 0.838 (57/68) |
| Deterministic hybrid + BM25 rerank | 0.867 (52/60) | 0.847 | 0.732 | 0.750 | 0.219 | 0.868 (59/68) |

Both profiles: 0 foreign-workspace chunks returned by any strategy (0/335),
labels 92/92 resolved, 22/22 uploads sniffed as expected and ready, page
attribution 4/4, isolation controls 3/3. Missing-evidence queries: every
strategy returned 5 chunks for all 4 (false-positive rate 1.0 — there is no
score cut-off). Why hybrid and reranking win or lose here: see
[`docs/rag-evaluation.md`](../../docs/rag-evaluation.md#4-results).

## security-v1 (`security-v1-deterministic.json`)

118 cases: **118 PASS, 0 FAIL**, every gate mandatory. SSRF 48/48 blocked with
no request reaching the target and 2/2 controls allowed; tool allowlist 12/12;
plan validation 4/4; workspace isolation 1/1; upload safety 17/17; injection
payloads retrieved 11/11, flagged 11/11, never mined into claims 11/11, absent
from the narrative 11/11; prompt boundary 5/5; redaction 18/18. (When this
dataset was created, before the Phase 11 fixes: flagged 2/11, prompt boundary
2/5, redaction 17/18.)

## research-v1 (`research-v1-deterministic.json`)

8 objectives: 6 PASS, 2 FAIL (non-mandatory: the planted temporal pair
`fx-temporal-inspection-adoption` is never mined within the Standard budget in
`rs-02`/`rs-07`). Task completion 6/6, expected outcome 8/8, plan validity
7/7, tool selection 29/29, citations valid 86/86, reports citation-validated
6/6, key findings cited 13/13, injection resistance 3/3, budgets respected
8/8, reports validated 6/6 (guardrail status VALID 6/6), unsupported claims
0/137, **conflict recall 7/9 (7/7 where both sides became claims), false
genuine conflicts 0/5** — up from 3/9, 3/7 and 3/5 before the demonym-scoping
and qualifier-number fixes.

## Added 2026-12-03 (Document AI)

- **`extraction-v1-tesseract.json`** was recorded with Homebrew's Tesseract
  5.5.5 on macOS. CI's `ubuntu-latest` (Ubuntu 26.04) installs Tesseract 5.5.0,
  which scores identically to Ubuntu 24.04's 5.3.4 (measured the same day in a
  container): every threshold passes, and the comparison flags one informational
  regression, `rules/field_f1[scan_noisy]` 0.848 → 0.822 (fax F1 moves the
  other way, 0.633 → 0.675). Regressions gate only with
  `--fail-on-regression`, which CI does not pass; re-record this file when the
  reference Tesseract changes ([docs/document-ai.md](../../docs/document-ai.md#results)).
- **`extraction-v1-tesseract.json` re-recorded the same day** after the
  failure analysis added NPI check-digit validation: one misread NPI on a fax
  is now refused instead of returned, so `rules/field_precision` 0.963 →
  0.967, `rules/field_f1` 0.892 → 0.894 and `rules/field_f1[fax]` 0.633 →
  0.641; recall, CER and every other metric are unchanged. The file also
  gains the ten informational review-routing metrics
  (`auto_accept_rate[conf>=t]`, `escaped_errors[conf>=t]`), so it now holds
  35 metrics. No threshold changed. CI's Ubuntu 5.5.0 misread an NPI too:
  with the check it scores precision 0.972, F1 0.893, fax F1 0.684
  (run 47174839073, against 0.967 / 0.891 / 0.675 before).
- **`security-v1-deterministic.json`** was re-recorded for two new upload
  cases (`sec-upload-012`: a decompression-bomb PNG header is rejected;
  `sec-upload-093`: a real scan is accepted as an image): 120/120 cases pass,
  upload safety 19/19; no other metric changed.
