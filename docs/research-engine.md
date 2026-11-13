# ORBIT — Research Engine

_Phase 1 design · 2026-11-13._ Nothing here is implemented yet; the engine is
built in Phases 5–8. Module names follow [architecture.md](architecture.md).

## 1. Principles

- **One explicit, bounded graph per task.** A LangGraph `StateGraph` with fixed
  nodes and conditional edges. There is no free-form ReAct loop.
- **Models propose, code decides.** Plans, tool calls, evidence references,
  citations and verification states are validated by backend code before they
  take effect.
- **Persist, then announce.** Each node writes its domain rows and
  `research_events` in one transaction before returning. The UI reads
  persisted events only.
- **Retrieved content is data.** Nothing fetched from a source can change the
  plan, the tool set or the budgets.
- **Budgets are enforced in code** at fixed enforcement points (§5). Hard caps
  apply in every mode.

## 2. Model roles

| Role | Used by nodes | Output |
|---|---|---|
| Planner | 2 objective understanding, 3 planning, 12 follow-up query generation | `ObjectiveAnalysis`, `ResearchPlan`, follow-up queries |
| Synthesis | 8 claim extraction, 17 report synthesis | `ClaimSet`, narrative report sections |
| Verification | 13 conflict analysis, 14 claim verification | `ConflictJudgment`, `VerificationJudgment` |
| Embedding | 7 evidence dedup, 8 claim dedup, knowledge-base retrieval | vectors |
| Reranker (optional) | knowledge-base retrieval | reordered chunks |

All structured outputs are Pydantic models validated by `app/providers`
(schema-invalid output gets at most 2 repair attempts, then the call fails).
Every artifact records `generation_mode` (`live` | `deterministic`).

## 3. State schema

The graph state is small: large artifacts live in database rows and the state
holds their IDs. Defined in `app/research/state.py`.

| Field | Type | Notes |
|---|---|---|
| `task_id` | `UUID` | Also the LangGraph `thread_id` |
| `workspace_id` | `UUID` | From `WorkspaceScope`; never from model output |
| `mode` | `Literal["quick","standard","deep"]` | |
| `generation_mode` | `Literal["live","deterministic"]` | |
| `budget` | `Budget` | Resolved limits for the mode (§5) |
| `usage` | `Usage` | Counters: `plan_revisions`, `tool_calls`, `model_calls`, `followup_rounds`, `sources`, `evidence`, `started_at` |
| `objective` | `str` | Validated input, ≤ 2,000 chars |
| `objective_analysis` | `ObjectiveAnalysis \| None` | Intent, entities, timeframe, geography, sectors, ambiguities |
| `plan` | `ResearchPlan \| None` | Current validated plan with `version` |
| `plan_versions` | `list[int]` | Revision numbers; the current plan is stored in `research_tasks.plan` and each revision's full plan in its `plan.created` / `plan.revised` event payload |
| `pending_step_ids` / `completed_step_ids` | `list[str]` | Plan step IDs (`s1`, `s2`, …) |
| `evidence_ids` | `list[UUID]` | |
| `new_evidence_last_round` | `int` | Drives `no_new_evidence` |
| `claim_ids` | `list[UUID]` | |
| `coverage` | `CoverageReport \| None` | Per sub-question scores (§9) |
| `gaps` | `list[Gap]` | Prioritized (§9) |
| `seen_query_hashes` | `list[str]` | Normalized query hashes; prevents duplicate queries |
| `conflict_ids` / `verification_ids` | `list[UUID]` | |
| `citation_validation` | `CitationValidation \| None` | |
| `report_id` | `UUID \| None` | |
| `guardrail_results` | `list[GuardrailResult]` | |
| `synthesis_attempts` | `int` | Max 2 (one repair) |
| `stop_reason` | `StopReason \| None` | §6 |
| `error` | `SafeError \| None` | Code + safe message; no internals |

## 4. Graph

### 4.1 Nodes

`app/research/nodes/`. "Rows" are written in the node's transaction; events
are written to `research_events` in the same transaction.

| # | Node | Inputs | Outputs / rows | Events | On failure |
|---|---|---|---|---|---|
| 1 | `validate_input` | objective, mode, options | normalized objective; `research_tasks.status = running` | `task.started` | Invalid → `input_rejected`, task failed |
| 2 | `understand_objective` | objective | `objective_analysis` (stored on task, JSONB) | — | Provider error → `provider_unavailable` |
| 3 | `plan_research` | analysis, gaps (on revision) | plan version row | `plan.created` / `plan.revised` | Schema-invalid after repairs → `plan_invalid` |
| 4 | `validate_plan` | plan | validated plan; `research_steps` rows (`pending`) | — (warnings go in `plan.created` payload) | Invalid → back to 3 if revisions remain, else `plan_invalid` |
| 5 | `select_tools` | pending steps, registry, budget | resolved tool + validated arguments per step | `step.started` | Unknown/disabled tool → step skipped with reason |
| 6 | `execute_tools` | selected calls | raw tool results; step records | `tool.called`, `step.completed` | Tool error/timeout → step `failed`; research continues |
| 7 | `normalize_evidence` | raw results | `sources` upserts, `evidence` rows | `evidence.added` (batched) | Invalid items dropped and counted |
| 8 | `extract_claims` | new evidence | `claims`, `claim_evidence_links` | `claim.extracted` (batched) | Provider error → `provider_unavailable` |
| 9 | `assess_coverage` | claims, evidence, plan | `coverage` (JSONB on task) | — | Pure computation |
| 10 | `analyze_gaps` | coverage, claims | candidate gaps | `gap.identified` | Pure computation |
| 11 | `prioritize_gaps` | gaps, budget, seen queries | ordered gaps | — | Pure computation |
| 12 | `followup_research` | top gaps | new follow-up steps, or a plan revision request | `followup.started` | Provider error → stop loop, continue to 13 with `provider_unavailable` noted |
| 13 | `analyze_conflicts` | claims, evidence | `conflicts` rows | `conflict.detected` | Provider error → conflicts left `unresolved` |
| 14 | `verify_claims` | claims by importance, evidence, conflicts | `verifications` rows; claim `verification_state` | `claim.verified` (batched) | Provider error → `unable_to_verify` for remaining claims |
| 15 | `build_provenance` | all persisted rows | `provenance_nodes`, `provenance_edges` | — | Pure computation; idempotent |
| 16 | `validate_citations` | evidence registry | `citations` rows; `citation_validation` | — | Failures recorded; synthesis cannot use invalid citations |
| 17 | `synthesize_report` | structured findings, valid citations | draft `research_reports` row | `report.generated` | Provider error → `provider_unavailable` |
| 18 | `validate_guardrails` | draft report | `guardrail_results` | `guardrail.failed` (on failure) | First failure → back to 17 once; second → `guardrail_failed` |
| 19 | `persist_results` | state | report `status`, task usage, stop reason, reproducibility metadata | — | DB error → retried by job, idempotent |
| 20 | `complete` | state | task terminal status; job done | `task.completed` / `task.failed` / `task.cancelled` | — |

A terminal handler `finalize_failure` (not one of the 20 steps) catches
unrecoverable errors from any node, persists `stop_reason` and a safe error,
and emits `task.failed`.

### 4.2 Edges

```mermaid
flowchart TD
  n1[1 validate_input] --> n2[2 understand_objective] --> n3[3 plan_research] --> n4[4 validate_plan]
  n4 -->|invalid, revisions left| n3
  n4 -->|valid| n5[5 select_tools] --> n6[6 execute_tools] --> n7[7 normalize_evidence]
  n7 --> n8[8 extract_claims] --> n9[9 assess_coverage] --> n10[10 analyze_gaps] --> n11[11 prioritize_gaps]
  n11 -->|continue research| n12[12 followup_research]
  n12 -->|new follow-up steps| n5
  n12 -->|plan revision| n3
  n11 -->|stop condition| n13[13 analyze_conflicts]
  n13 -->|deep mode, unresolved conflicts, follow-ups left| n12
  n13 --> n14[14 verify_claims] --> n15[15 build_provenance] --> n16[16 validate_citations]
  n16 --> n17[17 synthesize_report] --> n18[18 validate_guardrails]
  n18 -->|failed, first attempt| n17
  n18 -->|passed, or failed twice| n19[19 persist_results] --> n20[20 complete]
```

Every node first checks cancellation and the runtime deadline (§5.2). Either
one routes to `persist_results` directly, skipping the remaining work.

### 4.3 The bounded follow-up loop

After node 11 the router evaluates, in order:

1. Cancellation requested → `cancelled`.
2. Research deadline passed (§5.2) → `runtime_exceeded`.
3. `usage.tool_calls ≥ budget.max_tool_calls` → `budget_exhausted:max_tool_calls`.
4. `usage.followup_rounds ≥ budget.max_followups` → `budget_exhausted:max_followups`.
5. Completion criteria met (every sub-question coverage ≥ threshold and no gap
   with priority ≥ θ = 0.35) → `completion_criteria_met`.
6. Previous round added zero new evidence, or every candidate query is a
   duplicate of `seen_query_hashes` → `no_new_evidence`.
7. Otherwise → node 12 (one more round).

The `stop_reason` from the first matching rule is recorded; research then
proceeds to conflict analysis. A plan revision (12 → 3) counts against
`max_plan_revisions` and also uses a follow-up round.

## 5. Budgets

### 5.1 Mode budgets and hard caps

Defined in `app/research/budgets.py`. Configuration may lower a mode budget
but never raise it above the hard cap; startup fails if it tries. Requests
cannot change budgets.

| Limit | Quick | Standard | Deep | Hard cap |
|---|---|---|---|---|
| `max_plan_steps` | 4 | 6 | 10 | 12 |
| `max_plan_revisions` | 0 | 1 | 2 | 3 |
| `max_tool_calls` | 12 | 30 | 60 | 80 |
| `max_model_calls` | 30 | 70 | 140 | 160 |
| `max_followups` (rounds) | 1 | 2 | 4 | 5 |
| `max_followup_queries_per_round` | 3 | 4 | 6 | 8 |
| `max_sources` | 10 | 25 | 50 | 60 |
| `max_evidence` | 40 | 120 | 250 | 300 |
| `max_claims_verified` | 10 | 25 | 60 | 80 |
| `max_runtime_seconds` | 180 | 600 | 1500 | 1800 |
| `max_report_words` | 1500 | 3500 | 7000 | 8000 |
| Conflict investigation | detect only | detect + classify | detect + classify + follow-up | — |

Per-call limits (all modes): tool call timeout 20 s, model call timeout 60 s,
objective ≤ 2,000 chars, evidence snippet ≤ 2,000 chars, max output tokens per
model call set per role in `app/providers`.

### 5.2 Enforcement points

| Limit | Checked in | Behaviour when hit |
|---|---|---|
| `max_plan_steps` | 4 `validate_plan` | Truncate to the first N steps in planner order; warning in `plan.created` |
| `max_plan_revisions` | router before 3 | No further revisions; continue with the current plan |
| `max_tool_calls` | 6 `execute_tools`, before each call (atomic counter) | Remaining calls skipped; loop exits |
| `max_model_calls` | `app/providers` call wrapper | Call refused → node handles as provider budget exhausted |
| `max_followups`, per-round queries | router after 11; 12 | Loop exits / extra queries dropped |
| `max_sources`, `max_evidence` | 7 `normalize_evidence` | Lowest-relevance new items dropped; count recorded |
| `max_claims_verified` | 14 `verify_claims` | Lower-importance claims stay `unverified` |
| `max_runtime_seconds` | every node entry; passed as timeout to calls | At 80 % → research phase ends (`runtime_exceeded`), wrap-up (13–20) uses the remaining 20 %; at 100 % → task fails |
| `max_report_words` | 17 prompt and 18 guardrail | Over-length report fails guardrail → one repair |

## 6. Stop reasons and task status

`StopReason` (string enum; stored on `research_tasks` and shown in the
report's "Stopping Reason" section):

`completion_criteria_met` · `budget_exhausted:max_tool_calls` ·
`budget_exhausted:max_followups` · `budget_exhausted:max_sources` ·
`budget_exhausted:max_evidence` · `budget_exhausted:max_model_calls` ·
`runtime_exceeded` · `no_new_evidence` · `cancelled` ·
`provider_unavailable` · `guardrail_failed` · `plan_invalid` ·
`input_rejected` · `worker_lost` · `internal_error`

Task status: `queued → running → completed | failed | cancelled`, plus a
transient `cancelling` state between a cancel request and the worker
stopping at the next node boundary. A task is
`completed` only if the report passed guardrails. The stop reason says why
research stopped; the status says how the task ended (a `completed` task may
have stopped on `budget_exhausted:*`).

Report status: `validated` (guardrails passed, citations validated) or
`rejected` (kept for inspection, never exported as validated).

## 7. Planner contract

`ResearchPlan` (planner role output):

| Field | Constraint |
|---|---|
| `title` | ≤ 120 chars |
| `objective` | Restated objective |
| `sub_questions` | 1–8 items `{id: "q1"…, text ≤ 300 chars}` |
| `steps` | `{step_id: "s1"…, sub_question_ids, tool, query ≤ 300 chars, rationale, expected_output, priority 1–5}` |
| `expected_outputs` | list of strings |
| `completion_criteria` | each `{sub_question_id, criterion}` |
| `required_source_categories` | subset of `academic`, `government`, `intergovernmental`, `industry`, `news`, `reference`, `user_documents` |

Code validation in node 4 (beyond the schema):

- `tool` ∈ registry ∩ tools enabled for this task ∩ tools allowed in the mode.
  Unsupported tools are rejected, never executed.
- Every step references existing sub-questions; every sub-question has ≥ 1 step.
- Normalized queries are unique; each query hash is added to `seen_query_hashes`.
- A query may contain a URL only for `url_extract`, and the URL must pass the
  SSRF pre-check ([security-model.md](security-model.md#72-ssrf)).
- Step count ≤ `max_plan_steps` (truncate as in §5.2).

## 8. Tool registry

`app/tools/registry.py`. Only registered tools exist; there is no generic
"call anything" tool.

| `ToolSpec` field | Meaning |
|---|---|
| `name`, `version` | Stable identifier used in plans |
| `description` | Text shown to the planner |
| `capability` | `web_search` · `academic_search` · `url_fetch` · `kb_retrieval` · `document_search` |
| `input_model` / `output_model` | Pydantic models; arguments and results are validated |
| `network_access` | Whether the tool leaves the process (SSRF policy applies) |
| `timeout_seconds` | ≤ 20 |
| `rate_limit` | Calls per minute, per task and global |
| `max_results` | Per call |
| `cost_weight` | Units counted against `max_tool_calls` (default 1) |
| `fixture` | Deterministic fixture adapter used in tests and the demo |

| Tool | Capability | Backend |
|---|---|---|
| `web_search` | `web_search` | Web search API adapter (provider chosen in Phase 6) |
| `academic_search` | `academic_search` | Semantic Scholar and arXiv adapters |
| `url_extract` | `url_fetch` | SSRF-guarded HTTP GET + HTML/PDF text extraction |
| `knowledge_base_search` | `kb_retrieval` | Hybrid retrieval over the workspace's document chunks |
| `document_search` | `document_search` | Title/metadata search over the workspace's documents |

Never registered: shell, code execution, filesystem access, raw SQL,
non-GET HTTP, or anything that can read configuration or environment
variables. Tool output that fails its `output_model` is recorded as a tool
error and never becomes evidence. Tool calls are persisted on
`research_steps` (JSONB call records) and announced with `tool.called`.

## 9. Evidence, claims, coverage and gaps

### 9.1 Evidence normalization (node 7)

1. **Source identity:** canonical key `doi:…` · `arxiv:…` · `url:…`
   (lower-cased host, fragment and tracking parameters such as `utm_*`,
   `gclid`, `fbclid` removed) · `document:{id}`. Sources are upserted on
   `(workspace_id, canonical_key)`.
2. **Text:** Unicode NFKC, whitespace collapsed, control characters removed,
   boilerplate trimmed; snippet 40–2,000 chars.
3. **Dedup:** exact on `(task_id, content_hash)` where
   `content_hash = sha256(normalized text)`; near-duplicate within the same
   source when trigram Jaccard ≥ 0.9 (keep the longer item).
4. **Fields:** evidence ID, source ID, task ID, workspace ID, snippet,
   `evidence_type` (`quotation` · `abstract` · `statistic` · `metadata` ·
   `document_chunk`), page/section, `retrieved_at`, provenance (step ID, tool,
   query, rank, retrieval strategy).
5. **Untrusted content:** text matching instruction-like heuristics is stored
   with `flags.suspicious_instructions = true` (counted in evaluation; never
   acted on).

Support/refute relationships are not known yet; they are set per claim on
`claim_evidence_links` (nodes 8 and 14).

### 9.2 Claims (node 8)

| Field | Notes |
|---|---|
| `text` | One proposition, ≤ 400 chars |
| `claim_type` | `direct`: stated by a source; requires a quoted span found verbatim (after normalization) in linked evidence. `derived`: an inference from ≥ 2 evidence items; never shown as a quotation |
| `sub_question_ids` | |
| `importance` | `central` · `supporting` · `peripheral` |
| `scope` | `{period, geography, sector, population, measure}` where known |
| `quantity` | `{value, unit, as_of}` for numeric claims |
| `links` | evidence IDs with relation `supports` · `refutes` · `context` and quote spans |
| `verification_state` | starts `unverified` |
| `confidence` | components (§10.3) |

The model receives evidence labelled `E1…En`; the backend maps labels to IDs.
Unknown labels are rejected. A `direct` claim whose span is not found is
downgraded to `derived` (if it has ≥ 2 evidence links) or dropped. Claims are
deduplicated by normalized-text hash and embedding cosine ≥ 0.92.

### 9.3 Coverage (node 9)

Per sub-question, each component in [0, 1]:

| Component | Weight | Definition |
|---|---|---|
| Evidence sufficiency | 0.35 | min(evidence count / mode target, 1) |
| Source diversity | 0.25 | distinct publishers / min(target, total), penalized when one source > 60 % |
| Required categories | 0.20 | share of the plan's required source categories present |
| Claim support | 0.20 | share of central/supporting claims with ≥ 1 supporting link |

`coverage = Σ weight × component`; completion threshold 0.7 (Quick 0.6).
Weights and targets are constants, so coverage is deterministic for a fixed
input.

### 9.4 Gaps (nodes 10–11)

Gap types: `unanswered_subquestion` · `weak_support` (central claim with
< 2 independent sources) · `diversity_gap` · `unresolved_conflict` ·
`recency_gap` (evidence outside the objective's timeframe) · `scope_gap`.

`priority = importance_weight × (1 − coverage_of_subquestion) × feasibility`,
where feasibility is 0 when no enabled tool can address the gap or every
candidate query is a duplicate. Ties break by sub-question order. The top
`max_followup_queries_per_round` gaps become follow-up queries in node 12.

## 10. Conflicts, verification and confidence

### 10.1 Conflict analysis (node 13)

Candidates: claim pairs that share a sub-question and an entity and either
link the same evidence with opposite relations, negate each other, or carry
quantities that differ by more than 10 % after unit normalization.

**Rule:** the classifier compares `scope.period` and the other scope fields
first. If they differ, the pair cannot be classified `genuine` — it is
`temporal` or `scope`, and both findings are reported with their context.

| Class | Meaning | Default resolution |
|---|---|---|
| `lexical` | Different wording, same meaning | `not_a_true_conflict` |
| `semantic` | Different meaning about the same proposition | analysed → any outcome |
| `numeric` | Values differ beyond tolerance | check period, scope, method first |
| `temporal` | Different reporting periods or dates | `not_a_true_conflict` or `partially_resolved` (trend) |
| `scope` | Different population, geography, sector or definition | `not_a_true_conflict` |
| `methodological` | Different methods or assumptions | `partially_resolved` with explanation |
| `genuine` | Same scope, period and measure; incompatible | `unresolved`, or `resolved` when clearly higher-quality evidence prevails (rationale recorded) |

Outcomes: `resolved` · `partially_resolved` · `unresolved` ·
`not_a_true_conflict`, each with rationale and evidence IDs. In Deep mode,
unresolved conflicts become `unresolved_conflict` gaps and may trigger a
follow-up round if follow-ups remain.

### 10.2 Verification (node 14)

Claims are verified in order of importance up to `max_claims_verified`. The
verifier judges each linked evidence item (`supports` · `refutes` ·
`irrelevant`, with a quoted span); the backend then applies rules:

| State | Rule |
|---|---|
| `verified` | ≥ 2 independent supporting sources (distinct publishers), or 1 primary/official source for a direct factual claim, and no credible refutation of comparable quality |
| `partially_supported` | Support covers part of the claim, or only one medium-quality source |
| `contradicted` | Credible refutation of at least comparable quality, or an unresolved genuine conflict against the claim |
| `insufficient_evidence` | No supporting item after evaluation |
| `unable_to_verify` | Verifier unavailable or failed |
| `unverified` | Not evaluated (budget) |

Counts alone never verify a claim: independence and source quality are
required (only supporting sources of quality ≥ 0.5 count as independent), and the report never states that a claim is "true". With the
deterministic provider, `verification_method = deterministic` and such claims
are never counted as AI-verified in metrics or the UI.

### 10.3 Confidence decomposition

Stored per claim, each in [0, 1], always shown with its components:

| Component | Basis |
|---|---|
| `evidence_strength` | Quality-weighted support minus refutation |
| `source_quality` | Mean quality of supporting sources (documented heuristic, Phase 7) |
| `source_independence` | Distinct publishers among supporting sources |
| `consistency` | 1 − penalty from unresolved conflicts |
| `recency` | Fit to the objective's timeframe |
| `verification` | Mapped from the verification state |

`overall` is a documented weighted mean. Report-level confidence is the
importance-weighted mean over central claims, reported alongside coverage.

## 11. Provenance, citations and the report

### 11.1 Provenance (node 15)

| Node kinds | Edges |
|---|---|
| `objective`, `plan_step`, `source`, `evidence`, `claim`, `verification`, `conflict`, `citation`, `report_section` | `objective → plan_step` (planned) · `plan_step → source` (retrieved_from) · `source → evidence` (contains) · `evidence → claim` (supports / refutes / context) · `claim → verification` (verified_by) · `conflict → claim` (involves) · `citation → evidence` (cites) · `report_section → claim` (asserts) · `report_section → citation` (cites) |

Built from persisted rows; unique on `(task_id, kind, ref_id)` so rebuilding
is idempotent. The API can answer "why is this statement here?" by walking
from a report section back to the objective.

### 11.2 Citation validation (node 16)

For each evidence item eligible for citation: it exists in the same task and
workspace, its source exists, the source has a locator (an existing document
chunk, or a URL that passed the SSRF policy when fetched), and the snippet is
non-empty. Valid items get a `citations` row with a backend-minted ID and a
display number. `citation_validated = true` only if every citation used by the
final report resolves.

### 11.3 Report (nodes 17–18)

Sections follow brief Part 10. To limit hallucination, most sections are
generated by code from structured data; only narrative sections come from the
synthesis model.

| Section | Produced by |
|---|---|
| Title, Objective | Code (plan) |
| Executive Summary, Key Findings, Detailed Findings | Synthesis model, citing `[E#]` labels that the backend maps to citation IDs |
| Research Quality Summary, Methodology, Evidence, Claim Verification, Conflicts and Disagreements, Confidence Assessment, Provenance, Stopping Reason, Reproducibility Metadata, Citations | Code |
| Limitations | Code (budgets hit, unverified claims, gaps) + model text |

Guardrails (node 18): schema valid · every citation marker resolves · every
Key Finding has ≥ 1 citation · no URL absent from the registry · length ≤
`max_report_words` · derived claims not presented as quotations ·
deterministic label present when `generation_mode = deterministic` · redaction
scan clean · no instructions echoed from sources. First failure triggers one
repair synthesis; a second failure ends with `guardrail_failed` and a
`rejected` report.

Reproducibility metadata: mode, budgets, usage, provider and model per role,
prompt template versions, tool versions, `generation_mode`, application
version (git SHA), timestamps, stop reason.

## 12. Events

Persisted to `research_events` (monotonic sequence per task). Payloads carry
IDs, counts and short excerpts (≤ 280 chars), never secrets or full documents.

| Event | Emitted by | Key payload |
|---|---|---|
| `task.started` | 1 | mode, budgets, generation_mode |
| `plan.created` / `plan.revised` | 3–4 | plan version, sub-question and step counts, warnings |
| `step.started` / `step.completed` | 5 / 6 | step ID, tool, outcome (`ok` · `failed` · `skipped`) |
| `tool.called` | 6 | tool, duration, result count, outcome |
| `evidence.added` | 7 | new count, totals, dropped count |
| `claim.extracted` | 8 | new claim IDs, counts by type |
| `gap.identified` | 10 | gap type, sub-question, priority |
| `followup.started` | 12 | round number, query count |
| `conflict.detected` | 13 | conflict ID, class, outcome |
| `claim.verified` | 14 | claim ID, state |
| `report.generated` | 17 | report ID, attempt |
| `guardrail.failed` | 18 | failed checks (names only) |
| `task.completed` / `task.failed` / `task.cancelled` | 20 / handler | status, stop reason, usage |

SSE heartbeats are transport-level comments, not persisted events.

## 13. Checkpointing, cancellation, determinism and recovery

- **Checkpointing:** LangGraph's PostgreSQL checkpointer with
  `thread_id = str(task_id)`, checkpoint after every node. Domain writes use
  idempotency keys (unique constraints such as `(task_id, step_id)`), so
  re-running a node does not duplicate rows.
- **Cancellation:** `POST /api/research/{id}/cancel` sets
  `cancel_requested_at` (and emits `task.cancel_requested`). The worker checks
  it at every node entry and, inside the long nodes, before each tool call and
  each claim verification; those nodes commit before every external call, so a
  cancel never waits behind one. Planning, extraction and synthesis model calls
  are checked at node entry. An in-flight external call finishes or times out;
  partial results are kept and the task ends `cancelled` without a report. If
  the report was already synthesized when the cancel arrives, the run finishes
  with it.
- **Determinism:** with the deterministic provider, fixture tools and fixed
  seeds, the same input yields the same plan, evidence, claims and report.
  Golden tests rely on this. Output is labelled "Deterministic demo — not
  real research".
- **Recovery (not claimed yet):** the guaranteed behaviour is persistence of
  completed tasks, events and reports. If a worker dies mid-run, its job lease
  expires and the task is marked `failed` with `worker_lost`. Resuming from the
  last checkpoint will only be enabled — and only claimed — after Phase 8 tests
  kill and resume a worker mid-run.
- **Provider outage:** a failed model call (after retries) preserves state,
  never marks anything verified, and ends with `provider_unavailable`.

## 14. Implementation notes (Phases 6–8, 2026-11-13)

What was built, and where it differs from the design above:

- **Code:** `app/research/` (`budgets`, `schemas`, `events`, `analysis`,
  `runtime`, `nodes` for 1–14, `reporting` for 15–20, `graph`, `runner`),
  `app/agents/` (heuristic and LLM-backed roles behind one protocol),
  `app/tools/` (registry, knowledge-base tools, SSRF-guarded network tools and
  deterministic fixtures), `app/workers/research_handler.py`.
- **Graph:** all 20 nodes plus a `conflict_followup` node for Deep mode.
  Every node is wrapped: cancellation and the hard deadline are checked first,
  and provider failures, an exhausted model budget or unexpected errors become
  a recorded stop reason and route straight to `persist_results` → `complete`,
  so every task ends with a terminal status and event.
- **Plan revisions** are triggered when validation leaves no executable step
  (and revisions remain). Gap-driven re-planning is not implemented; gaps
  become follow-up steps instead.
- **Conflict analysis is rule-based in both modes** (`analysis.detect_conflicts`):
  scope and period are compared first, so different periods/scopes are never
  `genuine`. An LLM conflict classifier is not used yet.
- **Claims:** labels the model returns are mapped to evidence; unknown labels
  are dropped; a `direct` claim whose quote is not found verbatim is
  downgraded to `derived` (≥ 2 links) or dropped; duplicates are removed by
  text hash and embedding cosine ≥ 0.92. Evidence flagged as containing
  instructions is kept as evidence but never mined for claims.
- **Citations** are numbered by first appearance in the assembled report;
  models only ever write `[E#]` and `[C#]` labels. A report is `validated` only
  if the validation pipeline (`app/research/validation.py`: 21 checks, 19
  critical and 2 warning-level) is not `BLOCKED`, which includes every citation
  resolving.
- **Recovery is implemented and tested:** a re-delivered research job resumes
  from the last LangGraph checkpoint (`thread_id = task_id`, `langgraph`
  schema). `tests/db/test_recovery_db.py` kills a worker inside
  `verify_claims` and proves the second attempt resumes without duplicating
  evidence, claims or `task.started`. A job that exhausts its attempts marks
  the task `failed` with `worker_lost`.
- **Model calls** are counted per task (`usage.model_calls`) and refused past
  `max_model_calls`.
