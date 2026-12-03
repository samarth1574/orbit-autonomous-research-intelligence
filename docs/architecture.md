# ORBIT — Architecture

_Phase 1 design, updated through Phase 10 · 2026-11-13._ This describes the
system; the components below are implemented except where
[known limitations](known-limitations.md) say otherwise. What is verified is
tracked in [`PROJECT_STATUS.md`](../PROJECT_STATUS.md).

Companion documents: [database design](database-design.md) ·
[API design](api-design.md) · [research engine](research-engine.md) ·
[security model](security-model.md) · [decisions](decisions/README.md) ·
[known limitations](known-limitations.md) ·
[dependency baseline](dependency-baseline.md)

## 1. Goals and non-goals

**Goals**

- Turn a research objective into a report where every statement is traceable
  to evidence, sources and the step that collected it.
- Bounded autonomy: an explicit state graph with hard limits, never an
  open-ended agent loop.
- Workspace isolation enforced in the data-access layer, not in the UI.
- Fully runnable without paid credentials through a deterministic provider
  whose output is always labelled as such.
- Local-first: one Docker Compose stack mirrors the production topology.

**Non-goals for v1**

- Team workspaces in the UI (the schema supports memberships; v1 provisions
  one personal workspace per user).
- Real-time collaborative editing, billing, or multi-region deployment.
- Any tool that executes code, runs shell commands or touches the filesystem
  on the model's behalf.
- PDF export, unless a reliable implementation is proven in Phase 7.

## 2. System context

```mermaid
flowchart LR
  user(["Researcher<br/>(browser)"])
  subgraph orbit["ORBIT"]
    web["Web app<br/>React SPA"]
    api["API<br/>FastAPI"]
    worker["Worker<br/>LangGraph research + ingestion"]
    db[("PostgreSQL<br/>+ pgvector")]
  end
  clerk["Clerk<br/>identity"]
  llm["Model providers<br/>Anthropic · OpenAI · OpenAI-compatible"]
  search["Research sources<br/>web search API · Semantic Scholar · arXiv · public URLs"]

  user --> web
  web -->|REST + SSE| api
  web -.->|sign-in| clerk
  api -.->|JWKS| clerk
  api --> db
  worker --> db
  worker --> llm
  worker --> search
```

## 3. Components

| Component | Code | Runtime | Responsibility |
|---|---|---|---|
| Web app | `frontend/` | Static SPA | Clerk session, routing, TanStack Query cache, SSE client, all product screens |
| API | `backend/app` (`uvicorn app.main:app`) | Stateless HTTP | Auth, authorization, validation, task and document creation, read models, SSE streaming, exports |
| Worker | `backend/app/workers` (`python -m app.workers`) | Long-running process | Claims jobs from the PostgreSQL queue, runs the research graph and document ingestion, persists results and events |
| Database | PostgreSQL + pgvector | Stateful | System of record, job queue, research events, LangGraph checkpoints, vectors and full-text indexes |
| Providers | `backend/app/providers` | In-process adapters | LLM, embedding and reranking behind one interface; deterministic provider for offline use |
| Tools | `backend/app/tools` | In-process adapters | Allowlisted research tools (web search, academic search, URL extraction, knowledge-base and document retrieval) |

The API and worker share one codebase and one database. Neither keeps
request or task state in memory that matters after a restart.

## 4. Backend module layout

```text
backend/app/
├── main.py          app factory: middleware, routers, exception handlers
├── core/            settings, logging, redaction, errors, request context
├── auth/            Clerk JWT verification, dev identity, current principal
├── db/              engine, sessions, declarative base, workspace scope helpers
├── models/          SQLAlchemy ORM models
├── schemas/         Pydantic request/response models (API contract)
├── api/             thin routers; translate HTTP <-> services
├── services/        use cases and transaction boundaries
├── providers/       LLM, embedding and reranker adapters
├── tools/           research tool registry and adapters
├── rag/             parsing, chunking, embedding, hybrid retrieval, fusion
├── agents/          research roles: deterministic heuristics and LLM-backed (planner, extractor, verifier, narrator)
├── research/        LangGraph graph and nodes, budgets, schemas, events, runner
│   ├── analysis.py      quality, coverage, gaps, conflicts, verification rules, confidence (pure functions)
│   ├── reporting.py     provenance graph, citation registry, synthesis, persistence
│   ├── report_format.py section order, [E#]/[C#] reference syntax, status qualifiers
│   ├── validation.py    the report validation pipeline (guardrails)
│   └── injection.py     prompt-injection signals for retrieved text
├── tools/validation.py  tool-output validation and quarantine
├── evaluation/      metrics and evaluation runners
└── workers/         job queue consumer, job handlers, worker presence
```

As built, verification, provenance and guardrail logic live in
`research/analysis.py` and `research/reporting.py` rather than in separate
`verification/`, `provenance/` and `guardrails/` packages: they are graph
steps that share the task's session and state, and keeping the scoring rules
as pure functions in one module makes them easy to test deterministically.
Splitting them out is a mechanical refactor if they grow.

Two additions to the brief's suggested layout, both deliberate: `auth/`
keeps identity code out of `core/`, and `providers/` + `tools/` give the
model and tool adapters their own boundary so the research graph depends
only on interfaces.

**Dependency rule:** `api → services → {research, rag, agents} →
{db, models, providers, tools} → core`. Nothing
imports from `api`. Provider SDKs are imported only inside `providers/`.

## 5. Key flows

### 5.1 Research task

```mermaid
sequenceDiagram
  participant W as Web app
  participant A as API
  participant D as PostgreSQL
  participant K as Worker
  W->>A: POST /api/research {objective, mode}
  A->>D: one transaction: research_task (queued) + job + event task.created
  A-->>W: 202 {task_id}
  W->>A: GET /api/research/{id}/stream (SSE, Last-Event-ID)
  K->>D: claim job (FOR UPDATE SKIP LOCKED)
  loop each graph node
    K->>D: checkpoint + research_events + domain rows
    D-->>A: NOTIFY research_events
    A-->>W: SSE event (id = event sequence)
  end
  K->>D: report + task completed + event task.completed
  W->>A: GET /api/research/{id}/report
```

- Task creation, job enqueue and the first event commit atomically, so a task
  never exists without a job (no dual-write problem).
- The SSE endpoint reads **persisted** events; `LISTEN/NOTIFY` only wakes it.
  Reconnecting with `Last-Event-ID` replays from the database and never
  re-triggers execution.
- The worker checks for cancellation between graph nodes.

### 5.2 Document ingestion

`POST /api/documents` (multipart) → size limit and content-based type
detection → file stored under `var/uploads/{workspace_id}/{document_id}`
(path built from IDs, never from the uploaded filename) → `documents` row
(`pending`) + ingestion job → worker extracts, normalizes, chunks,
deduplicates, embeds and writes `document_chunks` → status `ready` or
`failed` with a safe error code.

### 5.3 Why a statement is in the report

`report section → claim → verification`, and `report section → citation →
evidence → source → document chunk or URL`, plus the `research_step` that
collected the evidence. Narrators reference claims as `[C#]` and evidence as
`[E#]`; both label spaces are minted by the backend, which numbers citations,
renders each claim's authoritative verification status and records the
claims each section states (the provenance `asserts` edges come only from
those references).

### 5.4 Report validation (guardrails)

```mermaid
flowchart LR
  S[synthesize_report] --> V1[schema]
  V1 --> V2[claim grounding]
  V2 --> V3[verification alignment]
  V3 --> V4[citation integrity<br/>re-read from the DB]
  V4 --> V5[workspace ownership]
  V5 --> V6[confidence]
  V6 --> V7[safety]
  V7 -->|VALID / WARNING| P[persist_results]
  V7 -->|BLOCKED, first time| R[repair: drop untrusted<br/>markers and lines] --> S
  V7 -->|BLOCKED again| F[task failed:<br/>guardrail_failed]
```

Each check records executed/passed/failed/skipped and its severity. A
critical failure blocks the report, and exports refuse blocked reports. See
[security.md §7](security.md#7-citation-integrity-and-report-guardrails).

### 5.5 Worker lifecycle and recovery

- Status: `queued → running → completed | failed | cancelled` (or
  `running → cancelling → cancelled`); transitions are validated on the model
  and terminal states never change. While `running`, `phase` tracks the graph
  (`planning → researching ⇄ analysing → verifying → synthesizing →
  validating → finalizing`), each change emitting `task.phase`.
- Jobs are claimed with `FOR UPDATE SKIP LOCKED` under a renewable lease. A
  worker that dies leaves an expired lease; the next worker reclaims the job
  and the research graph **resumes from its LangGraph checkpoint**
  (`thread_id = task_id`). A job whose lease expires on its final attempt is
  failed (`lease_expired`) and its task marked `worker_lost`, so a job that
  keeps killing workers cannot loop.
- Workers keep a heartbeat row fresh and delete it on graceful shutdown;
  `GET /api/system/status` reports online/stale/offline and this workspace's
  queue from it.

| Scenario | Behaviour | Proof |
|---|---|---|
| Browser refresh / closed tab | Execution continues in the worker; the UI reloads persisted state | stream only reads persisted events |
| SSE reconnect | `Last-Event-ID` replays persisted events; never re-executes | `test_research_lifecycle_over_http` |
| API restart | All results read back unchanged through a new app and pool | `test_results_survive_an_api_restart` |
| Worker crash mid-run | Resume from checkpoint, no duplicated evidence or claims | `test_worker_crash_mid_run_resumes_from_checkpoint` |
| Worker dies on the last attempt | Job failed, task `worker_lost` | `test_a_job_whose_worker_dies_on_its_last_attempt_fails_the_task` |
| Database interruption | The worker loop logs, backs off (exponential, capped at 30 s) and resumes; in-flight jobs become claimable when their lease expires | `test_worker_survives_a_database_interruption` |
| Tool timeout / error | Step fails with a safe code; research continues with other steps | `tests/tools/test_registry_integration.py` |
| LLM failure after retries | Run halts with `provider_unavailable`; nothing is marked verified | `app/research/graph.py` guard |
| Duplicate create request | Same task returned for the same `Idempotency-Key` (serialized per workspace) | lifecycle and concurrency tests |
| Concurrent tasks | At most 3 active per workspace, enforced under an advisory lock | `test_concurrent_creates_respect_the_active_task_limit` |

## 6. Data ownership and isolation

- Every private table has `workspace_id NOT NULL` with a foreign key.
- Services receive a `WorkspaceScope(workspace_id, user_id)` derived from the
  authenticated principal. Repository functions for private data require it;
  there is no unscoped variant.
- Child-to-parent links use composite foreign keys on
  `(workspace_id, id)` so a row cannot reference a row in another workspace.
- Vector and full-text queries always include the workspace predicate in SQL.
- Unknown and foreign resource IDs both return `404 not_found` with an
  identical body.

## 7. Cross-cutting conventions

| Concern | Convention |
|---|---|
| IDs | UUIDv4 generated by the application; strings in the API |
| Time | `timestamptz` in UTC; ISO-8601 in the API |
| Errors | `{"error": {"code", "message", "request_id", "details?"}}`; validation details name the field and issue but never echo input values |
| Request IDs | `X-Request-ID` accepted if it matches `^[A-Za-z0-9-]{8,64}$`, otherwise generated; returned on every response and included in every log line |
| Logging | JSON lines via stdlib `logging`, with a redaction filter for tokens, keys, `Authorization` headers and credentials in URLs |
| Configuration | Environment variables (see `.env.example`), validated at startup; production refuses unsafe configuration |
| Pagination | Cursor-based: `limit` (default 20, max 100) and opaque `cursor`; responses `{items, next_cursor}` |
| API versioning | Prefix `/api`; a breaking change introduces `/api/v2` |
| Generation mode | Every task, report and evaluation records `generation_mode`: `live` or `deterministic`; the UI shows it |

Health endpoints (implemented in Phase 2):

- `GET /api/health` → `200 {"status": "ok", "service": "orbit-api", "version": "<semver>"}`
  — liveness only; no configuration details.
- `GET /api/ready` → `200 {"status": "ready", "checks": {"database": "ok"}}` or
  `503 {"status": "not_ready", "checks": {"database": "unavailable"}}` — never
  includes hostnames, URLs or exception text.

## 8. Research modes

Quick, Standard and Deep map to concrete budgets (plan steps, tool calls,
follow-ups, sources, evidence, runtime, report length). The numbers and the
enforcement points are defined in [research-engine.md](research-engine.md).
Hard limits apply in every mode and cannot be raised by the request.

## 9. Deployment view

- **Local:** `docker compose up --build` runs PostgreSQL (pgvector), API,
  worker and web app with health checks and a persistent volume. Unit tests
  run without Docker.
- **Production-oriented:** the same images; managed PostgreSQL with pgvector;
  secrets from the environment; migrations run as a one-off job before the
  new version starts; API horizontally scalable; workers scale by count
  because job claiming is `SKIP LOCKED`.

## 10. Decision index

| ADR | Decision |
|---|---|
| [0001](decisions/0001-monorepo-and-tooling.md) | Monorepo; uv for Python, pnpm for the frontend |
| [0002](decisions/0002-postgres-job-queue.md) | Durable execution through a PostgreSQL job queue; Redis not adopted initially |
| [0003](decisions/0003-clerk-authentication.md) | Clerk sessions with backend JWT verification; gated dev identity |
| [0004](decisions/0004-model-provider-abstraction.md) | Provider interface with capability flags and a deterministic provider |
| [0005](decisions/0005-workspace-isolation.md) | Workspace isolation in the data-access layer; RLS as later hardening |
| [0006](decisions/0006-embeddings-in-pgvector.md) | pgvector with one configured embedding dimension per deployment |
| [0007](decisions/0007-pdf-parsing-library.md) | pypdf for PDF text extraction (license compatibility) |
| [0008](decisions/0008-sse-over-persisted-events.md) | SSE served from persisted events, woken by LISTEN/NOTIFY |
| [0009](decisions/0009-frontend-toolchain.md) | Frontend toolchain: TypeScript 5.9 (TS 7 lacks type-aware lint support), Vite 8, Vitest 5 |
| [0010](decisions/0010-ocr-tesseract.md) | Tesseract OCR for scans (subprocess, no shell; settings chosen by measurement); pypdfium2 renders image-only PDF pages |

## 11. Open questions

- ~~Which web search API backs the web search tool.~~ **Resolved (Phase 6):**
  Brave Search API (`app/tools/web.py`), behind the same adapter boundary;
  deterministic runs use the synthetic fixture corpus instead.
- ~~Whether LangGraph's PostgreSQL checkpointer resumes an interrupted run
  cleanly.~~ **Resolved (Phase 8):** yes — a worker killed inside
  `verify_claims` is resumed from its checkpoint without duplicating evidence
  or claims (`tests/db/test_recovery_db.py`).
- Default live models — the Anthropic default is configured
  (`app/providers/registry.py`); a measured live comparison is Phase 11 work.
  The default embedding model (`bge-small-en-v1.5`) was chosen by the
  retrieval-v1 benchmark (`evals/baselines/`).
