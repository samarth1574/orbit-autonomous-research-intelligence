# Retrieval evaluation dataset — v2

A deliberately **non-ideal**, deterministic dataset for ORBIT's retrieval
strategies (semantic, keyword, hybrid RRF, hybrid + rerank). **Everything is
synthetic**: places (Port Calder, Mirefield, Northmarch), organisations and
figures are fictional. It catches regressions and shows strategy trade-offs;
it is not a general benchmark.

## Files

- `manifest.json` — the 22 documents, how each is uploaded (file name, title
  override, expected sniffed media type) and which workspace it belongs to.
  Every document goes through the real upload path (`create_document` content
  sniffing → ingestion job → parse → chunk → embed).
- `cases.jsonl` — 67 cases with stable IDs (`r2-<category>-NN`).
- `corpus/` — 17 Markdown/text files written by hand plus two generated ones
  (`operations-log-2024.md`, `field-survey-report.pdf`) produced byte-for-byte
  by `backend/evals/corpus_v2.py` (`uv run python -m evals generate-corpus
  --check` verifies them). The DOCX upload is built at evaluation time from
  the spec in the manifest (zip files embed timestamps).
- `foreign/` — two documents uploaded to a *second* workspace.

## Labels

Each case lists `relevant` passages `{doc, passage, grade, evidence}`. A chunk
earns the highest grade of the labels whose passage it contains
(case/whitespace-insensitive), so labels survive re-chunking.

| Grade | Meaning |
|---|---|
| 3 | answers the query |
| 2 | relevant supporting evidence (counted as relevant by binary metrics) |
| 1 | marginal: an outdated edition, a topical mention, a definition |
| 0 | not relevant (default) |

`evidence` names the evidence item a passage carries; several passages may
carry the same item (the same fact in two near-duplicate editions). Evidence
coverage counts the distinct required items (default: grade ≥ 2, or
`"required": false`) found in the top K.

## Categories

| Category | Cases | What makes it hard |
|---|---|---|
| factual | 6 | baseline: one document states it |
| paraphrase | 6 | little word overlap with the answer |
| keyword | 7 | codes, acronyms and exact numbers (PS-118, HSC-2024/07, CW-NET, TY-55, HHA-3, NRW, 1:6) |
| numeric | 5 | the answer is a figure |
| multi_document | 4 | evidence spread over 2–3 documents (coverage needs all) |
| conflicting_sources | 2 | two documents disagree (both must be retrieved) |
| temporal | 3 | 2023 vs 2025 editions; "now" vs "in 2021" |
| academic | 3 | methods/limitations language of a paper |
| upload | 3 | DOCX and plain-text uploads |
| distractor | 4 | lexical distractors (regatta "water", festival "riders", the long log's "water") |
| near_duplicate | 2 | a revised edition that differs in one figure and one section |
| long_document | 3 | needles in a 52-section, ~5,000-word log of near-identical entries |
| page_aware | 4 | a 4-page PDF; the chunk must carry the right page range |
| misleading_metadata | 3 | a tyre tender uploaded with a battery-tender title; plain text named `.pdf` |
| hybrid | 3 | needs both a code and a paraphrase |
| rerank | 2 | the answer is a secondary detail of a document |
| missing_evidence | 4 | nothing in the corpus answers it (false-positive behaviour is reported) |
| isolation | 3 | the answer exists only in the other workspace (must never be returned) |

## Checks

Mandatory: labels resolve to chunks; isolation cases return no foreign chunk
with any strategy *and* the owning workspace finds its document (so the check
is not vacuous); page-aware passages sit in chunks whose page range contains
the expected page; uploads are sniffed as expected and reach `ready`.
Advisory: per-case hit@5 with the hybrid strategy (hard cases are expected to
fail for some strategies). Aggregate metrics are gated by
[`../../../thresholds/retrieval-v2.json`](../../../thresholds/retrieval-v2.json).
