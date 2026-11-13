# ORBIT — Interview questions and answers

Technically accurate explanations of the design choices, each tied to the code
that implements it. Measured numbers come from
[rag-evaluation.md](rag-evaluation.md); limitations are in
[known-limitations.md](known-limitations.md).

## Why LangGraph?

Research here is a **bounded workflow with loops**, not a chat. LangGraph gives
an explicit `StateGraph` (`backend/app/research/graph.py`): 21 named nodes
(validate input → understand → plan → validate plan → select/execute tools →
normalize evidence → extract claims → coverage → gaps → prioritize →
follow-up ↺ → conflicts (→ Deep-mode conflict follow-up) → verify → provenance → citations → synthesize →
guardrails ↺ → persist → complete) with conditional edges for the follow-up
loop, plan revision and the single report repair. Two things mattered:

1. **Checkpointing.** LangGraph's PostgreSQL checkpointer persists state after
   every node (`thread_id = task_id`), so a worker that dies mid-graph is
   resumed from the last checkpoint by the next worker instead of starting
   over — tested by killing a worker inside `verify_claims`.
2. **Control stays in code.** Every node runs through a guard that checks
   cancellation and the runtime deadline and converts provider failures or an
   exhausted model budget into a recorded stop reason. Loop bounds come from
   budgets; `RECURSION_LIMIT` only catches bugs.

State is deliberately small (IDs and counters); artifacts live in rows, so the
checkpoint stays cheap and the database is the source of truth.

## Why an explicit research plan?

A plan makes the run **inspectable and enforceable**. The planner returns a
structured `ResearchPlan` (sub-questions, steps, one tool per step,
completion criteria). Code then validates it: steps must use allowlisted,
available tools, reference known sub-questions and fit `max_plan_steps`; a
plan with no executable step is revised once (budget permitting) and then the
task fails with `plan_invalid`. Coverage, gaps and follow-ups are all measured
against the plan's sub-questions, and the plan (with revisions) is shown in
the UI and exported for reproducibility.

## How does hybrid RAG work here?

Ingestion (`app/rag/`) sniffs the real file type, extracts text with page and
section structure, normalizes it and chunks it by structure (220-word windows
with 40-word overlap by default) keeping page numbers and character offsets.
Each chunk is embedded with a short **contextual header** (document title and
section path). Rows store a `vector(384)` with an HNSW cosine index and a
generated `tsvector` with a GIN index.

At query time (`app/rag/retrieval.py`) the retriever runs:

- **semantic** — pgvector cosine search;
- **keyword** — PostgreSQL full-text search (`websearch_to_tsquery`, ranked);
- **hybrid** — both lists fused with **Reciprocal Rank Fusion**
  (`score = Σ 1 / (k + rank)`, `k = 60`), which needs no score calibration
  between cosine similarity and `ts_rank`;
- **reranked** — hybrid candidates re-scored by a cross-encoder.

Every query carries the workspace predicate in SQL.

## Why pgvector?

One system of record. Vectors, full-text indexes, documents, research rows,
the job queue, events and LangGraph checkpoints all live in PostgreSQL, so
workspace isolation is enforced by the same composite foreign keys and SQL
predicates everywhere, transactions span "write evidence + emit event", and
there is one thing to back up. HNSW gives good recall/latency at this scale.
The trade-off: one embedding dimension per deployment
([ADR 0006](decisions/0006-embeddings-in-pgvector.md)), and a dedicated vector
database would scale further.

## Why local embeddings?

`BAAI/bge-small-en-v1.5` (384 dimensions, via fastembed/ONNX) runs on CPU with
no API key, so semantic retrieval and its evaluation are **real** in a fresh
clone and in a demo without paid services. It was chosen by the retrieval
benchmark, not by popularity. CI uses a deterministic hash embedder so tests
are fast and reproducible; the local model is opt-in for tests and the
default for running the app.

## Why cross-encoder reranking?

A bi-encoder embeds query and passage separately; a cross-encoder reads them
together and scores relevance more precisely, at higher cost — so it is
applied only to the fused candidate list. On the benchmark it improved
ranking quality (MRR) over plain hybrid but cost some Recall@5 on this small
corpus; [rag-evaluation.md](rag-evaluation.md) has the measured trade-off.
A BM25 lexical reranker is the no-download fallback.

## How does claim verification work?

1. **Extraction.** Claims are extracted per evidence batch; models refer to
   evidence only by label (`E3`). A `direct` claim must carry a quote that is
   found verbatim in its evidence, otherwise it is downgraded to `derived`
   (needs ≥ 2 evidence links) or dropped. Duplicates are removed by text hash
   and embedding cosine ≥ 0.92. Evidence flagged as containing instructions is
   never mined.
2. **Judging.** Each claim is judged against candidate evidence (supports /
   refutes / irrelevant).
3. **Deciding — in code.** A rule table (`analysis.verification_status`)
   decides: no relevant evidence → `insufficient_evidence`; refuting evidence
   of comparable quality → `contradicted`; part of a genuine conflict →
   `partially_supported`; ≥ 2 independent publishers or a high-quality primary
   source for a direct claim → `verified`; otherwise `partially_supported`.
   Counts alone never verify.
4. **Confidence** is decomposed (evidence strength, source quality,
   independence, consistency, recency, verification) with fixed weights, and
   the report validator re-checks that it is complete and consistent.
5. **Reporting.** Narrators reference claims as `[C#]`; the backend renders the
   authoritative status ("**Contradicted — not established:**",
   "**Partially supported:** … _Limitation: …_"), so model prose cannot upgrade
   a verdict.

## How is provenance represented?

As rows: `provenance_nodes` (objective, plan step, source, evidence, claim,
verification, citation, report section) and typed `provenance_edges`
(`planned`, `retrieved_from`, `contains`, `supports`/`refutes`, `verified_by`,
`cites`, `asserts`, …),
built by the graph from persisted research rows. A report section `asserts`
exactly the claims it references; a citation `cites` one evidence row. The API
serves a focused subgraph (`GET …/provenance?focus=claim:<id>&depth=2`) and a
claim's path back to the objective, and the Provenance Explorer only draws
persisted edges.

## How is prompt injection handled?

Architecturally first, detection second (details in
[security.md §3](security.md#3-prompt-injection)):

- The planner never sees retrieved text, so a source cannot choose tools.
- Only read-only tools exist; unknown tools are rejected.
- Instructions live in the system prompt; retrieved text and claims are in
  escaped `<evidence>`/`<findings>` blocks declared untrusted, so a source
  cannot close the block or forge a new one.
- Models output labels, never IDs; verification status is rendered by the
  backend; citations are minted by the backend and validated.
- Retrieved text is scanned for nine attack classes; flagged evidence is never
  mined for claims and its text is withheld from the report; echoed
  instructions block the report.

## How is workspace isolation enforced?

In the data layer, not the UI: `workspace_id NOT NULL` on every private table,
composite `(workspace_id, id)` foreign keys (the database rejects
cross-workspace references), a required `WorkspaceScope` on every service
query, the workspace predicate inside vector and full-text SQL, and identical
404s for foreign and unknown IDs. The report validator re-checks ownership of
everything a report cites, and evidence normalization quarantines document
items from another workspace. A two-user IDOR suite covers every private
endpoint.

## How do background tasks work?

`POST /api/research` writes the task, its job and the `task.created` event in
**one transaction** (no dual write), under a per-workspace advisory lock that
also enforces the rate and concurrency limits and `Idempotency-Key`
semantics. Workers (`python -m app.workers`) claim jobs with
`FOR UPDATE SKIP LOCKED` under a renewable lease, so any number can run.
Failures retry with exponential backoff; a lease that expires means the
worker died, and the job is reclaimed (resuming from the checkpoint) unless it
was the last attempt, in which case it fails and the task is marked
`worker_lost`. Redis was not needed ([ADR 0002](decisions/0002-postgres-job-queue.md)).

## How does SSE reconnect?

Events are rows with a per-task sequence number assigned in the same
transaction (`UPDATE research_tasks SET event_seq = event_seq + 1 …
RETURNING`), so sequence order equals commit order. The stream endpoint
replays persisted events after `Last-Event-ID` (or `?after=`), then waits on
`LISTEN/NOTIFY` (with a polling fallback), sends heartbeats, and closes after
a terminal event. Reconnecting only reads; it never touches execution. The
browser client resumes with the last seen ID and backs off on errors.

## How does model evaluation work?

Two layers, kept separate:

- **Deterministic** (runs in CI): retrieval metrics (Recall@K, Precision@K,
  MRR, nDCG@K, hit rate, context relevance, evidence coverage) on versioned
  synthetic datasets through the real ingestion pipeline and retriever, plus
  research-graph and security suites; thresholds are checked against computed
  values and the CLI exits non-zero on failures.
- **Model-dependent** (live): requires provider keys and reports `SKIPPED`
  without them — never `PASS`.

See [rag-evaluation.md](rag-evaluation.md) for datasets, metrics and the
measured results.

## How does the application handle outages?

| Outage | Behaviour |
|---|---|
| Model provider | Bounded retries with backoff; then the run halts with `provider_unavailable`; nothing is marked verified |
| Search/academic API or URL fetch | That step fails with a safe code (timeout, blocked, upstream error); research continues with other steps |
| Database | API readiness reports `unavailable`; the worker logs, backs off and resumes |
| Worker crash | Lease expiry → another worker resumes from the checkpoint |
| Browser/network | Execution continues server-side; SSE replays on reconnect |

## What limitations remain?

Honestly listed in [known-limitations.md](known-limitations.md). The main
ones: live LLM research, real Clerk sign-in and the Brave adapter against the
real API are not verified (no credentials); deterministic mode uses synthetic
fixture sources and template prose and is labelled as such; conflict
classification is rule-based; injection signals are pattern-based (the
architectural controls are not); redaction is pattern-based; the evaluation
corpora are small and synthetic, so the numbers show regressions and
trade-offs, not general benchmark performance; rate limits are per API
instance.
