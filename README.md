# ORBIT — Autonomous Research Intelligence

An autonomous deep-research intelligence platform that performs adaptive
multi-source research, verifies claims, tracks evidence provenance, detects
conflicting sources and generates citation-backed research reports.

> **Status: Phases 0–5 complete — foundation, architecture, backend, identity, hybrid RAG with measured retrieval quality, and the model provider layer. Phases 6–10 in progress.**
> Running today: Clerk JWT auth and workspace isolation, document ingestion (PDF/DOCX/Markdown/text), hybrid retrieval over pgvector + full-text search, the model provider layer and the retrieval evaluation.
> Everything under "Planned" describes the target system, not working features. The [project status](#project-status)
> table is the source of truth for what is implemented and verified.

## Why ORBIT

Traditional RAG retrieves relevant text and generates an answer. ORBIT is
designed to work like a research analyst:

**Plan → Investigate → Gather evidence → Analyse → Detect conflicts → Verify →
Track provenance → Synthesize → Validate → Report**

Every statement in a final report is meant to be traceable back to where it
came from:

**Objective → Research step → Source → Evidence → Claim → Verification →
Citation → Report section**

## Planned capabilities

- **Research planning** — decomposes an objective into sub-questions, ordered
  steps and completion criteria; plans are validated before execution.
- **Bounded autonomous research** — an explicit LangGraph state graph with hard
  limits on tool calls, follow-ups, sources, runtime and report length. No
  open-ended agent loops.
- **Hybrid RAG** — page-aware document ingestion, pgvector dense retrieval,
  PostgreSQL full-text search, Reciprocal Rank Fusion and optional reranking,
  always scoped to the user's workspace.
- **Evidence and claims** — normalized, deduplicated evidence; structured
  factual claims with importance and confidence components.
- **Conflict intelligence** — distinguishes genuine contradictions from
  temporal, scope or methodological differences.
- **Verification** — claims are classified as verified, partially supported,
  contradicted, unverified, insufficient evidence or unable to verify.
- **Provenance and citations** — citations are issued by a backend-owned
  evidence registry, never invented by a model, and validated before a report
  is marked citation-validated.
- **Guardrails** — retrieved content is treated as untrusted data; tool
  allowlists, SSRF protection, upload validation and secret redaction.
- **Live research workspace** — progress streamed over SSE from persisted
  events, so closing the browser never loses a running task.

### Research modes (planned)

| Mode | Behaviour |
|---|---|
| Quick | Small budget, fewer searches and follow-ups, fastest report |
| Standard | Balanced coverage, normal source diversity, standard verification |
| Deep | More iterations, greater source diversity, extra conflict investigation, stronger verification |

Each mode maps to real resource limits; hard limits are always enforced.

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
fails below the thresholds in `evals/thresholds/`. Details and caveats:
[`evals/baselines/README.md`](evals/baselines/README.md).

## Architecture (planned)

```mermaid
flowchart LR
  UI["Web app<br/>React · TypeScript · Vite"] -->|REST + SSE| API["API<br/>FastAPI"]
  UI -.->|sign-in| AUTH["Clerk"]
  API -.->|JWT verification| AUTH
  API --> DB[("PostgreSQL<br/>+ pgvector")]
  API --> QUEUE["Durable job queue"]
  QUEUE --> WORKER["Research worker<br/>LangGraph"]
  WORKER --> DB
  WORKER --> TOOLS["Research tools<br/>web · academic · documents"]
  WORKER --> MODELS["Model provider layer<br/>Anthropic · OpenAI · compatible · deterministic"]
```

| Layer | Planned technology |
|---|---|
| Frontend | React, TypeScript (strict), Vite, Tailwind CSS, accessible component primitives, React Router, TanStack Query, React Hook Form, Zod |
| Backend | Python, FastAPI, Pydantic, SQLAlchemy 2.x, Alembic, structured logging |
| Research engine | LangGraph with PostgreSQL checkpointing |
| Data | PostgreSQL + pgvector; Redis only if justified for jobs or rate limiting |
| Auth | Clerk (frontend sessions, backend JWT verification) |
| Models | Provider abstraction: Anthropic, OpenAI, OpenAI-compatible endpoints, deterministic offline provider |
| Quality | pytest, Vitest, React Testing Library, Playwright, deterministic evaluation suite, GitHub Actions |
| Local dev | Docker Compose |

Exact versions are pinned in Phase 1 after checking current stable releases.

## Repository layout (planned)

```text
.
├── backend/            FastAPI app, research engine, migrations, tests
├── frontend/           React application
├── evals/              Deterministic evaluation datasets and harness
├── infra/              Docker and deployment configuration
├── docs/               Architecture, design docs, decisions (ADRs)
├── scripts/            Repository tooling (secrets scan, health check)
├── release/            Release reports
└── .github/workflows/  CI
```

Local runtime data (uploads, exports, logs, scratch databases) goes under
`var/`, which is git-ignored.

## Getting started

There is nothing to run yet beyond repository tooling:

```bash
git clone https://github.com/samarth1574/orbit-autonomous-research-intelligence.git
cd orbit-autonomous-research-intelligence
scripts/repo-health-check.sh   # local disk, remote, branch, tracked files, secrets, GitHub backup
scripts/scan-secrets.sh        # secrets scan on its own
```

Configuration is documented in [`.env.example`](.env.example). Copy it to
`.env` (git-ignored) when the backend lands in Phase 2.

## Project status

| Phase | Scope | Status |
|---|---|---|
| 0 | GitHub and local foundation | Done |
| 1 | Architecture and contracts | Done |
| 2 | Backend foundation | Done |
| 3 | Database and identity | Done (backend) |
| 4 | Document ingestion and RAG | Done |
| 5 | AI model/provider layer | Done |
| 6 | Autonomous research graph | Not started |
| 7 | Intelligence and provenance | Not started |
| 8 | Persistence and streaming | Not started |
| 9 | Frontend foundation | In progress |
| 10 | Intelligence frontend | In progress |
| 11 | Guardrails and evaluation | Not started |
| 12 | Production and release | Not started |
| 13 | Independent final audit | Not started |

Details: [`PROJECT_STATUS.md`](PROJECT_STATUS.md) ·
[`IMPLEMENTATION_PLAN.md`](IMPLEMENTATION_PLAN.md)

## Documentation

- [`docs/project-brief.md`](docs/project-brief.md) — the original product and engineering brief
- [`IMPLEMENTATION_PLAN.md`](IMPLEMENTATION_PLAN.md) — phases, acceptance criteria, dependencies
- [`PROJECT_STATUS.md`](PROJECT_STATUS.md) — current phase, blockers, next action
- [`CONTRIBUTING.md`](CONTRIBUTING.md) — workflow, commit and security rules

## Security

Never commit `.env` files, API keys, tokens or private keys. Run
`scripts/scan-secrets.sh` before every push. See
[`CONTRIBUTING.md`](CONTRIBUTING.md#secrets-and-security).

## License

[MIT](LICENSE)
