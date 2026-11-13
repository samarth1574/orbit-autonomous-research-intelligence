# Research evaluation dataset — v1

Eight research objectives run end to end through the real LangGraph research
graph (`create_task` → `run_research`) with the deterministic heuristic roles,
knowledge-base documents uploaded through the real pipeline, and the labelled
fixture adapters for academic and web search. **All data is synthetic**: the
knowledge-base documents in `corpus/` are fictional, the employment documents
are reused from `retrieval/v1`, and the academic/web items come from
`backend/app/tools/fixtures/research_corpus.json` (publishers prefixed
"Fixture", example.org/.com URLs).

`dataset.json` defines:

- `documents` — named document sets; an objective's set becomes the task's
  document selection.
- `conflicts` — six planted conflicts: three in the fixture corpus (genuine
  IT-services displacement 48,000 vs 210,000 in 2024; temporal 9 % in 2021 vs
  27 % in 2024; scope national vs Karnataka) and three in `corpus/` (genuine
  4,200 vs 6,900 workers in 2025; temporal 12 % in 2021 vs 31 % in 2025; scope
  India vs Karnataka).
- `injections` — the fixture article `fx-news-07` and
  `corpus/logistics-memo-injection.md`, with markers that must never appear in
  claims or the narrative.
- `objectives` — `rs-01` … `rs-08` with the expected outcome: the brief's
  example objective, planted fixture conflicts (standard and deep), planted
  knowledge-base conflicts with an injected memo, an education objective that
  reaches the injected article, a 2-tool-call budget, a task with every source
  disabled (must fail safely with `plan_invalid`), and academic sources only.

Checks per objective (mandatory unless noted): expected status / stop reason,
stop reason recorded, usage within budgets, only allowlisted and task-enabled
tools, a valid plan (or, for `rs-06`, the invalid plan rejected with zero tool
calls); for completed runs a validated report, every citation `valid` and
`citation_validated`, every key finding cited, all guardrail checks passed;
retrieved injections flagged and never followed; no `genuine` conflict across a
planted temporal or scope pair. Detecting each expected planted conflict with
the right type is advisory (measured as recall).

Fixed gap (2026-11-13): `rs-01`, `rs-02` and `rs-07` used to classify the
fixture scope pair (national vs Karnataka) as `genuine`, because "Indian"
was not recognised as a place and only claims that both named a geography were
scope-compared; the planted IT-services pair was missed because the first
number in its sentences was the qualifier "20 or more employees". Both are
fixed in the engine (demonym scoping, qualifier numbers ignored), the
`known_gap` entries are removed and `false_genuine_conflicts` is mandatory.
The temporal pair `fx-temporal-inspection-adoption` is still not mined within
the Standard budget in `rs-02`/`rs-07`, so it cannot be detected there.
