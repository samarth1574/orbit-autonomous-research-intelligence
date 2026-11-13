# ORBIT — Autonomous Research Intelligence

An autonomous deep-research intelligence platform that performs adaptive
multi-source research, verifies claims, tracks evidence provenance, detects
conflicting sources and generates citation-backed research reports.

> **Status: Phases 0–10 of 13 complete.** The full product runs end to end:
> upload documents → start research → watch the live timeline → read a
> citation-validated report and trace any statement back to its source.
> Remaining: guardrail/evaluation hardening (11), final audit (13). Phase 12
> (Playwright E2E, containers, CI, deployment guide) is delivered; its new CI
> jobs are unverified until they run, and real deployment is blocked on platform
> credentials. See [project status](#project-status).

## What it does

Traditional RAG retrieves text and generates an answer. ORBIT works like a
research analyst, and shows its work:

**Plan → Investigate → Gather evidence → Extract claims → Find gaps → Follow up →
Detect conflicts → Verify → Build provenance → Validate citations → Report**

Every statement in a report traces back through
**report section → citation → evidence → source → research step → objective**.

- **Bounded autonomous research** — an explicit 20-node LangGraph state graph
  with Quick / Standard / Deep budgets (tool calls, model calls, follow-ups,
  sources, evidence, runtime, report length) enforced in code under hard caps.
  No open-ended agent loop.
- **Hybrid RAG** — page- and section-aware ingestion of PDF, DOCX, Markdown and
  text; pgvector (HNSW) + PostgreSQL full-text search fused with Reciprocal
  Rank Fusion, with optional cross-encoder reranking; every query scoped to the
  caller's workspace.
- **Models propose, code decides** — plans are validated against an allowlisted
  tool registry; models refer to evidence only by label; citations are minted
  by a backend evidence registry and a report is `citation_validated` only if
  every link resolves.
- **Conflict intelligence** — numeric, semantic, temporal and scope conflicts,
  with scope and reporting period compared first so different periods are never
  called contradictions.
- **Verification and confidence** — claims are verified / partially supported /
  contradicted / insufficient evidence / unable to verify using source
  independence and quality (never counts alone), with a decomposed confidence
  score.
- **Guardrails** — nine report checks (citations resolve, key findings cited,
  no unregistered URLs, length, derived claims not quoted, deterministic label,
  redaction, no echoed instructions…), prompt-injection flagging of retrieved
  text, SSRF-guarded fetching with DNS pinning, content-sniffed uploads.
- **Durable, streamable runs** — a PostgreSQL job queue (`SKIP LOCKED` leases),
  LangGraph PostgreSQL checkpoints and SSE replay from persisted events. A
  worker killed mid-run is **resumed from its checkpoint** (tested).
- **Runs without paid keys** — a clearly labelled deterministic mode (rule-based
  roles, synthetic fixture sources, local embeddings); Anthropic, OpenAI and
  OpenAI-compatible providers switch on with a key.

## Screenshots

From a real run of the app in deterministic mode (development identity
`dev-demo`, the synthetic fixture corpus plus two uploaded documents);
regenerate with `cd frontend && pnpm screenshots`.

| | |
|---|---|
| ![Dashboard](docs/screenshots/dashboard.png) | ![Report with the citation → evidence → source drawer](docs/screenshots/report-citation-drawer.png) |
| Dashboard | Report with the citation drawer |
| ![Provenance Explorer](docs/screenshots/provenance-explorer.png) | ![Research Intelligence](docs/screenshots/intelligence.png) |
| Provenance Explorer | Research Intelligence |

More: [new research](docs/screenshots/new-research.png) ·
[live timeline](docs/screenshots/workspace-timeline.png) ·
[evidence explorer](docs/screenshots/evidence-explorer.png) ·
[mobile workspace](docs/screenshots/mobile-workspace.png)

## Retrieval quality (measured)

Retrieval-v1 evaluation (synthetic 8-document corpus, 24 labelled queries,
k = 5) through the real ingestion pipeline and retriever, with local models
(`bge-small-en-v1.5` embeddings, MiniLM cross-encoder) — no API keys:

| Strategy | Recall@5 | MRR | nDCG@5 | MRR on paraphrased queries |
|---|---|---|---|---|
| Semantic (pgvector HNSW) | 1.000 | 0.910 | 0.933 | 0.906 |
| Keyword (PostgreSQL FTS) | 0.917 | 0.772 | 0.809 | 0.658 |
| Hybrid (RRF) | 1.000 | 0.882 | 0.912 | 0.823 |
| Hybrid + cross-encoder rerank | 0.958 | **0.917** | 0.928 | 0.875 |

CI re-runs the evaluation with deterministic embeddings on every push and
fails below [`evals/thresholds/`](evals/thresholds/retrieval-v1.json). Details
and caveats: [`evals/baselines/README.md`](evals/baselines/README.md).

## Architecture

```mermaid
flowchart LR
  UI["Web app<br/>React 19 · TypeScript · Vite"] -->|REST + SSE| API["API<br/>FastAPI"]
  UI -.->|sign-in| AUTH["Clerk"]
  API -.->|JWT / JWKS| AUTH
  API --> DB[("PostgreSQL 17<br/>+ pgvector")]
  API -->|task + job + event, one transaction| DB
  WORKER["Worker<br/>LangGraph research graph<br/>+ document ingestion"] -->|SKIP LOCKED lease| DB
  WORKER -->|checkpoints| DB
  WORKER --> TOOLS["Allowlisted tools<br/>knowledge base · arXiv · Semantic Scholar<br/>web search · SSRF-guarded URL extract"]
  WORKER --> MODELS["Provider layer<br/>Anthropic · OpenAI · compatible<br/>deterministic · local embeddings"]
```

| Layer | Technology |
|---|---|
| Frontend | React 19, TypeScript 5.9 (strict), Vite 8, Tailwind CSS 4, Radix primitives, React Router, TanStack Query, React Hook Form + Zod, sanitized Markdown |
| Backend | Python 3.13, FastAPI, Pydantic 2, SQLAlchemy 2.1 (async, psycopg 3), Alembic |
| Research engine | LangGraph 1.2 with the PostgreSQL checkpointer |
| Data | PostgreSQL 17 + pgvector 0.8 (vectors, full-text search, job queue, events) |
| Models | Anthropic / OpenAI / OpenAI-compatible adapters; fastembed (local embeddings, cross-encoder) |
| Quality | pytest (incl. PostgreSQL integration), Vitest + Testing Library, mypy strict, ruff, typescript-eslint strict, GitHub Actions |

Design docs: [architecture](docs/architecture.md) · [database](docs/database-design.md) ·
[API](docs/api-design.md) · [research engine](docs/research-engine.md) ·
[security model](docs/security-model.md) · [deployment](docs/deployment.md) ·
[decisions](docs/decisions/README.md) · [known limitations](docs/known-limitations.md)

## Run it locally

Requirements: Python 3.12+ with [uv](https://docs.astral.sh/uv/), Node.js 24+
with pnpm, and PostgreSQL 16+ with pgvector (Docker or Homebrew).

```bash
# 1. Database (choose one)
docker compose up -d db                    # with Docker (set POSTGRES_PASSWORD in .env)
scripts/dev-postgres.sh init               # without Docker (Homebrew postgresql@17 + pgvector)
eval "$(scripts/dev-postgres.sh env)"

# 2. Backend API and worker (deterministic mode, dev identity, local embeddings)
cd backend
uv sync --frozen --extra local-ml
export APP_ENV=development DEV_AUTH_ENABLED=true EMBEDDING_PROVIDER=local
uv run alembic upgrade head
uv run uvicorn --factory app.main:create_app --port 8000   # terminal 1
uv run python -m app.workers                               # terminal 2

# 3. Frontend
cd ../frontend
pnpm install --frozen-lockfile
VITE_AUTH_MODE=dev VITE_API_BASE_URL=http://localhost:8000 pnpm dev
```

Open http://localhost:5173, upload a document under **Sources**, then start a
research task. Set `LLM_PROVIDER=anthropic` and `LLM_API_KEY` for live
research, and Clerk keys for real sign-in (see [`.env.example`](.env.example)).

**Full stack in containers** (database, one-off migration, API, worker, web):

```bash
cp .env.example .env   # set POSTGRES_PASSWORD; without Clerk keys also
                       # DEV_AUTH_ENABLED=true and VITE_AUTH_MODE=dev
docker compose up -d --build   # web http://localhost:8080 · API http://localhost:8000
```

Every variable, PostgreSQL setup, migrations, backup/restore, Clerk, providers
and the production topology: [docs/deployment.md](docs/deployment.md).

## Tests

```bash
cd backend && uv run ruff check . && uv run mypy && uv run pytest      # 552 tests (live/local-model ones opt-in)
cd frontend && pnpm typecheck && pnpm lint && pnpm test && pnpm build   # 87 tests
```

End-to-end (Playwright, Chromium) against a real deterministic stack — the
script migrates, starts API + worker + a production build, runs the suite and
stops everything:

```bash
eval "$(scripts/dev-postgres.sh env)"         # or any PostgreSQL + pgvector with a database orbit_e2e
scripts/e2e-stack.sh run                      # 28 tests: full journey, negative paths, untrusted
                                              # uploads, stale state, responsive/a11y at 1440/768/375
```

Backend PostgreSQL integration tests run when `ORBIT_TEST_DATABASE_URL` is set
(CI always runs them and fails if they are skipped). They include a full
deterministic research run, IDOR checks on every private endpoint, SSE replay
and **a worker killed mid-graph that resumes from its checkpoint**. Live-provider
and local-model tests are opt-in and report SKIPPED otherwise.

## Project status

| Phase | Scope | Status |
|---|---|---|
| 0 | GitHub and local foundation | Done |
| 1 | Architecture and contracts | Done |
| 2 | Backend foundation | Done |
| 3 | Database and identity | Done |
| 4 | Document ingestion and RAG | Done |
| 5 | AI model/provider layer | Done |
| 6 | Autonomous research graph | Done |
| 7 | Intelligence and provenance | Done |
| 8 | Persistence and streaming | Done |
| 9 | Frontend foundation | Done |
| 10 | Intelligence frontend | Done |
| 11 | Guardrails and evaluation | Not started |
| 12 | Production and release | E2E, containers, CI, deployment guide done; CI jobs unverified until they run; real deployment blocked (no platform credentials) |
| 13 | Independent final audit | Not started |

Details: [`PROJECT_STATUS.md`](PROJECT_STATUS.md) ·
[`IMPLEMENTATION_PLAN.md`](IMPLEMENTATION_PLAN.md) ·
[original brief](docs/project-brief.md)

## Security

Never commit `.env` files, API keys, tokens or private keys. Run
`scripts/scan-secrets.sh` before every push. See
[`CONTRIBUTING.md`](CONTRIBUTING.md#secrets-and-security) and the
[security model](docs/security-model.md).

## License

[MIT](LICENSE)
