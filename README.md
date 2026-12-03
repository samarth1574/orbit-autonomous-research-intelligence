# ORBIT — Autonomous Research Intelligence

[![CI](https://github.com/samarth1574/orbit-autonomous-research-intelligence/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/samarth1574/orbit-autonomous-research-intelligence/actions/workflows/ci.yml)

ORBIT is an autonomous deep-research platform. It decomposes a complex
objective, researches it across your documents, academic sources and the web,
combines semantic and keyword retrieval, tracks where every piece of evidence
came from, finds conflicting findings, verifies claims, enforces citation and
safety guardrails, and produces a reproducible, citation-backed report.

> **Status: Phases 0–13 complete, plus a Document AI extension** (OCR,
> field-extraction evaluation, model × prompt comparison with latency and
> cost). Everything below runs locally without paid API keys and is covered
> by automated tests — 805 backend tests (including PostgreSQL integration
> and real Tesseract OCR), 106 frontend tests, 28 Playwright browser tests and
> five evaluation suites, all in CI, plus container builds and a Compose smoke
> test in CI. Not yet exercised: live LLM research and live model extraction,
> real Clerk sign-in, Brave search against the real API, and a cloud
> deployment — all blocked on credentials and documented as such. See
> [what is verified](#what-is-verified).

![Research workspace with the live timeline](docs/screenshots/workspace-timeline.png)

## Why this is more than RAG

Conventional RAG retrieves passages and asks a model to answer. ORBIT works
like a research analyst and **shows its work**:

**Plan → select tools → research → collect evidence → extract claims → find
gaps → follow up → detect conflicts → verify → build provenance → validate
citations and guardrails → report → export**

- **Bounded autonomy.** An explicit 21-node LangGraph state graph, not an
  open-ended agent loop. Quick / Standard / Deep budgets (plan steps and
  revisions, tool and model calls, follow-ups, sources, evidence, claims
  verified, runtime, report length) are enforced in code under hard caps, and
  every limit has a test that hits it.
- **Hybrid RAG.** Page- and section-aware ingestion of PDF, DOCX, Markdown,
  text and scans (Tesseract OCR for images and image-only PDF pages, with
  per-page confidence); local `bge-small-en-v1.5` embeddings in pgvector (HNSW) plus
  PostgreSQL full-text search, fused with Reciprocal Rank Fusion and reranked
  by a cross-encoder; every query scoped to the caller's workspace.
- **Models propose, code decides.** Plans are validated against a read-only
  tool allowlist; models reference evidence (`E#`) and claims (`C#`) only by
  label; the backend mints citation numbers and renders each finding's
  verification status itself, so model prose cannot upgrade a verdict.
- **Verified, traceable claims.** A rule table decides verified / partially
  supported / contradicted / insufficient evidence (counts alone never
  verify), with a decomposed confidence score. Every report statement traces
  section → claim → verification → evidence → source → research step →
  objective, as persisted provenance edges.
- **Conflict intelligence.** Numeric, semantic, temporal and scope conflicts;
  period and scope are compared before values, so different years or regions
  are never called contradictions.
- **Guardrails a report cannot bypass.** After every synthesis attempt a
  validation pipeline checks schema, claim grounding, verification alignment,
  citation integrity (re-read from the database), workspace ownership,
  confidence and safety, and returns `VALID` / `WARNING` / `BLOCKED`. Blocked
  reports cannot be exported.
- **Prompt-injection resistant by design.** The planner never sees retrieved
  text; untrusted text reaches models only inside escaped data blocks; nine
  attack classes are flagged and never mined into claims.
- **Durable and streamable.** A PostgreSQL job queue (`SKIP LOCKED` leases),
  LangGraph PostgreSQL checkpoints and SSE replay from persisted events. A
  worker killed mid-run is resumed from its checkpoint; one killed on its last
  attempt fails the task cleanly; the worker survives database outages — all
  tested.

## Screenshots

From a real run in deterministic mode (development identity, the synthetic
fixture corpus plus two uploaded documents); regenerate with
`cd frontend && pnpm screenshots`.

| | |
|---|---|
| ![Report with the citation → evidence → source drawer](docs/screenshots/report-citation-drawer.png) | ![Provenance Explorer](docs/screenshots/provenance-explorer.png) |
| Report: validation status, citation integrity and the citation drawer | Provenance Explorer |
| ![Research Intelligence](docs/screenshots/intelligence.png) | ![Dashboard](docs/screenshots/dashboard.png) |
| Research Intelligence | Dashboard |

More: [new research](docs/screenshots/new-research.png) ·
[evidence explorer](docs/screenshots/evidence-explorer.png) ·
[mobile workspace](docs/screenshots/mobile-workspace.png)

## Evaluation (measured)

All corpora are **synthetic and small** — the numbers demonstrate the pipeline
and catch regressions; they are not a general benchmark. Every metric is
computed by `python -m evals` through the real ingestion pipeline, retriever
and research graph, checked against [thresholds](evals/thresholds/), and run in
CI. Full method and results: [docs/rag-evaluation.md](docs/rag-evaluation.md).

**Retrieval** (k = 5, local models: `bge-small-en-v1.5` + MiniLM cross-encoder):

| Strategy | v1: Recall@5 | v1: MRR | v2: Hit Rate@5 | v2: MRR | v2: Evidence coverage |
|---|---|---|---|---|---|
| Semantic (pgvector HNSW) | 1.000 | 0.910 | 0.967 | 0.868 | 0.926 |
| Keyword (PostgreSQL FTS) | 0.917 | 0.778 | 0.767 | 0.598 | 0.779 |
| Hybrid (RRF, k = 60) | **1.000** | 0.903 | 0.900 | 0.807 | 0.897 |
| Hybrid + cross-encoder | 0.958 | **0.917** | **1.000** | **0.869** | **0.971** |

retrieval-v1: 8 documents, 24 queries. retrieval-v2: 22 documents, 67 cases
covering paraphrase, keyword-dependent, numeric, multi-document, near-duplicate,
distractor, long-document, page-aware, uploaded, conflicting, temporal,
academic, misleading-metadata, missing-evidence and cross-workspace queries.
0 of 335 returned chunks ever came from another workspace. On this corpus plain
hybrid is *worse* than dense retrieval (a repetitive log dominates keyword
ranks); reranking the fused candidates is best — the evaluation doc explains why.

**Security** (`security-v1`, 120 deterministic cases, all gates mandatory):
120/120 — SSRF 48/48 blocked with nothing reaching the target, tool allowlist
12/12, upload safety 19/19 (including fake and decompression-bomb images),
injection payloads flagged / never mined / never narrated 11/11, prompt
boundary 5/5, redaction 18/18.

**Research agent** (`research-v1`, 8 objectives, deterministic): task
completion 6/6, plan validity 7/7, tool selection 29/29, citations valid
86/86, reports validated 6/6, unsupported claims 0/137, injection resistance
3/3, budgets respected 8/8, conflict recall 7/9 with 0/5 false "genuine"
conflicts. The **live** (model-dependent) suite reports SKIPPED without a key —
never PASS.

**Document AI** (`extraction-v1`: 30 synthetic insurance cards, referrals and
prior authorizations; Tesseract 5.5.5, rules extractor — full method, OCR
settings sweep and failure analysis in [docs/document-ai.md](docs/document-ai.md)):

| Capture condition | OCR CER | Field F1 | Straight-through |
|---|---|---|---|
| Digital PDF (text layer) | 0.000 | 1.000 | 6/6 |
| Clean scan, 300 dpi | 0.001 | 0.993 | 8/9 |
| Noisy phone photo | 0.085 | 0.848 | 0/9 |
| 100 dpi fax | 0.150 | 0.641 | 0/6 |
| **All** | 0.056 | **0.894** (P 0.967, R 0.831) | 14/30 |

0/12 hallucinated values for absent fields, 30/30 documents classified, 3/3
printed prompt injections ignored, and NPIs verified by their check digit (a
misread one is refused, not returned). **Review routing**: sending documents
whose OCR confidence is below 0.9 to a person would auto-accept 15/30 with
none of the 7 wrong values escaping review; the product's 0.6 page flag
would let 5 of 7 through (threshold read off this corpus, so measured, not
deployed); Ubuntu's Tesseract packages (5.5.0 in CI,
5.3.4 on 24.04) score 0.891.
`python -m evals compare` runs the same documents through models × prompt
versions and tabulates accuracy, p50/p95 latency, tokens and estimated
$ / 1k documents; **no live model numbers yet** (no API key — those rows
report SKIPPED).

## Architecture

```mermaid
flowchart LR
  UI["Web app<br/>React 19 · TypeScript · Vite"] -->|REST + SSE| API["API<br/>FastAPI"]
  UI -.->|sign-in| AUTH["Clerk"]
  API -.->|JWT / JWKS| AUTH
  API -->|task + job + event, one transaction| DB[("PostgreSQL 17 + pgvector<br/>data · vectors · FTS · queue<br/>events · checkpoints")]
  WORKER["Worker<br/>LangGraph research graph<br/>+ document ingestion"] -->|SKIP LOCKED lease · heartbeat| DB
  WORKER --> TOOLS["Read-only tools<br/>knowledge base · documents · arXiv<br/>Semantic Scholar · Brave · SSRF-guarded URL fetch"]
  WORKER --> MODELS["Provider layer<br/>Anthropic · OpenAI · compatible<br/>deterministic · local embeddings + reranker"]
  WORKER --> GUARD["Validation pipeline<br/>VALID / WARNING / BLOCKED"]
```

| Layer | Technology |
|---|---|
| Frontend | React 19, TypeScript 5.9 (strict), Vite 8, Tailwind CSS 4, Radix primitives, React Router, TanStack Query, React Hook Form + Zod, sanitized Markdown |
| Backend | Python 3.13, FastAPI, Pydantic 2, SQLAlchemy 2.1 (async, psycopg 3), Alembic |
| Research engine | LangGraph 1.2 with the PostgreSQL checkpointer |
| Data | PostgreSQL 17 + pgvector 0.8 (vectors, full-text search, job queue, events, checkpoints) |
| Models | Anthropic / OpenAI / OpenAI-compatible adapters; fastembed (local embeddings and cross-encoder) |
| Quality | pytest (incl. PostgreSQL), Vitest + Testing Library, Playwright, mypy strict, ruff, typescript-eslint strict, gitleaks, GitHub Actions |
| Delivery | Multi-stage non-root Docker images, full-stack Compose, CI image build + smoke test |

Design and reference docs: [architecture](docs/architecture.md) ·
[research engine](docs/research-engine.md) · [RAG evaluation](docs/rag-evaluation.md) ·
[Document AI](docs/document-ai.md) ·
[security](docs/security.md) ([threat model](docs/security-model.md)) ·
[database](docs/database-design.md) · [API](docs/api-design.md) ·
[deployment](docs/deployment.md) · [decisions](docs/decisions/README.md) ·
[known limitations](docs/known-limitations.md) ·
[final engineering audit](docs/final-engineering-audit.md) ·
[demo script](docs/demo-script.md) · [interview Q&A](docs/interview-questions.md)

## Run it locally

Requirements: Python 3.12+ with [uv](https://docs.astral.sh/uv/), Node.js 24+
with pnpm, PostgreSQL 16+ with pgvector (Docker or Homebrew), and Tesseract 5
for scanned uploads (`brew install tesseract` / `apt-get install
tesseract-ocr`; optional — without it scans fail with `ocr_unavailable`).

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
A 4-minute walkthrough is in [docs/demo-script.md](docs/demo-script.md).

**Full stack in containers** (database, one-off migration, API, worker, web):

```bash
cp .env.example .env   # set POSTGRES_PASSWORD; without Clerk keys also
                       # DEV_AUTH_ENABLED=true and VITE_AUTH_MODE=dev
docker compose up -d --build   # web http://localhost:8080 · API http://localhost:8000
```

Every variable, PostgreSQL setup, migrations, backup/restore, Clerk, providers
and the production topology: [docs/deployment.md](docs/deployment.md).

## Tests and quality gates

```bash
cd backend && uv run ruff check . && uv run mypy && uv run pytest   # 805 passed; live/opt-in skipped
cd backend && uv run python -m evals run                            # retrieval, security, research, extraction
cd backend && uv run python -m evals compare --model anthropic:claude-haiku-5-5   # add --live for real calls
cd frontend && pnpm typecheck && pnpm lint && pnpm test && pnpm build   # 106 tests
scripts/e2e-stack.sh run              # 28 Playwright tests against a real deterministic stack
python3 scripts/quality_report.py     # every gate → release/final-quality-report.json
```

PostgreSQL integration tests run when `ORBIT_TEST_DATABASE_URL` is set; CI
always runs them and fails if any is skipped. Live-provider, live-tool and
local-model tests are opt-in and report SKIPPED otherwise. CI runs the backend,
frontend, Playwright, container build + Compose smoke test, gitleaks over the
full history and the repository secrets scan on every push.

## What is verified

| Area | Status |
|---|---|
| Research graph, budgets, verification, conflicts, provenance, guardrails | Tested (deterministic and scripted-model tests on PostgreSQL) |
| Hybrid retrieval and its evaluation | Measured with local models; deterministic profile gated in CI |
| OCR and field extraction (`extraction-v1`) | Measured on Tesseract 5.5.5 (Homebrew), 5.3.4 and 5.5.0 (Ubuntu); gated in CI with Ubuntu's Tesseract |
| Workspace isolation, IDOR, SSRF, uploads, injection, redaction | Tested (unit, PostgreSQL, evaluation suite, Playwright) |
| Persistence, API restart, worker crash and resume, database outage | Tested |
| Browser journey, negative paths, responsive layouts | Playwright, locally and in CI |
| Containers and Compose stack | Built and smoke-tested in CI (not built locally: no Docker buildx on the development machine) |
| Backup and restore | Run with `pg_dump`/`pg_restore` (row counts and indexes identical) |
| Live LLM research, live model extraction comparison, real Clerk sign-in, Brave API, cloud deployment | **Blocked** — no credentials; adapters and configuration are tested with doubles and documented |

## Project status

All 14 phases (0–13) are complete, plus the Phase 14 Document AI extension; see [`PROJECT_STATUS.md`](PROJECT_STATUS.md)
for each milestone's commit and verification, [`IMPLEMENTATION_PLAN.md`](IMPLEMENTATION_PLAN.md)
for acceptance criteria and the [final engineering audit](docs/final-engineering-audit.md)
for the independent review. The original brief is in
[docs/project-brief.md](docs/project-brief.md).

## Security

Never commit `.env` files, API keys, tokens or private keys; run
`scripts/scan-secrets.sh` before every push (CI also runs gitleaks). See
[docs/security.md](docs/security.md) and [`CONTRIBUTING.md`](CONTRIBUTING.md#secrets-and-security).

## License

[MIT](LICENSE)
