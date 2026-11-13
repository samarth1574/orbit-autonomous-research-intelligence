# Dependency Baseline

_Established 2026-11-13 (Phase 1–2)._ Versions were checked against PyPI, npm,
GitHub releases and nodejs.org on that date. The brief asks to verify current
stable releases before installing and then **not upgrade unnecessarily**;
this file is that baseline.

## Policy

- **Lockfiles are the source of truth:** `backend/uv.lock` today;
  `frontend/pnpm-lock.yaml` from Phase 9.
- **Supply-chain cooldown:** the backend resolves with
  `exclude-newer = "2026-11-06T00:00:00Z"` (`backend/pyproject.toml`), so only
  releases at least about a week old are used. Several packages had releases
  *on the baseline date itself*, and those were deliberately not taken.
- **Ranges:** `pyproject.toml` lower bounds equal the locked baseline; upper
  bounds stop at the next major version (or minor version for 0.x packages
  and SQLAlchemy, which break within those ranges).
- **Upgrades are deliberate:** move the `exclude-newer` date, re-lock, run the
  full gate, and record the change here.

## Backend (locked in `backend/uv.lock`)

| Package | Locked | Latest on PyPI at baseline | Notes |
|---|---|---|---|
| Python | 3.12+ (dev: 3.13.1) | — | CI runs 3.13 |
| fastapi | 0.162.0 | 0.162.6 (released the baseline day) | cooldown |
| starlette | 1.10.0 | — | via FastAPI |
| uvicorn[standard] | 0.54.0 | 0.54.0 | |
| pydantic | 2.14.3 | 2.14.3 | |
| pydantic-settings | 2.16.2 | 2.16.3 (released the baseline day) | cooldown |
| sqlalchemy[asyncio] | 2.1.8 | 2.1.8 | async engine |
| alembic | 1.20.1 | 1.20.1 | |
| psycopg[binary] | 3.3.8 | 3.3.9 (released one day before the baseline) | cooldown; psycopg 3 also used by the LangGraph checkpointer |
| pytest | 9.2.0 | 9.2.0 | dev |
| pytest-asyncio | 1.4.1.post1 | 1.5.0 (released one day before the baseline) | dev, cooldown |
| httpx | 0.28.1 | 0.28.1 | runtime (JWKS fetches); `httpx2` 2.16.0 is also declared — the anthropic/openai SDKs and Starlette's TestClient use it |
| ruff | 0.17.4 | 0.17.5 | dev |
| mypy | 2.4.1 | 2.4.1 | dev, strict mode |
| uv | 0.13.8 | 0.13.8 | tooling |

**Added in Phases 3–5** (locked in `uv.lock`, within the cooldown): psycopg-pool 3.3.3,
httpx2 2.16.0, PyJWT 2.15.1 + cryptography 50.0.2, pgvector 0.5.1, numpy 2.5.4,
langgraph 1.2.20 + langgraph-checkpoint-postgres 3.2.0, anthropic 2.6.0,
openai 3.46.0, pypdf 6.21.4, python-docx 1.2.0, python-multipart 0.0.33;
optional `local-ml` extra: fastembed 0.9.1 (onnxruntime 1.31.1).
Local database: PostgreSQL 17.12 + pgvector 0.8.7 (Homebrew); CI: `pgvector/pgvector:pg17`.

**Originally planned for later phases** (latest stable at baseline):
langgraph 1.2.x, langgraph-checkpoint-postgres 3.2.x, pgvector 0.5.x, PyJWT 2.15.x
+ cryptography 50.x, anthropic 2.8.x, openai 3.50.x, pypdf 7.x
([ADR 0007](decisions/0007-pdf-parsing-library.md)), python-docx 1.2.x,
python-multipart 0.0.x.

## Frontend (Phase 9)

Locked in `frontend/pnpm-lock.yaml` with a 7-day `minimumReleaseAge`; chosen versions
and the TypeScript 5.9 decision are in [ADR 0009](decisions/0009-frontend-toolchain.md)
(e.g. Vite 8.3.6, React 19.3.1, React Router 8.5.1, Tailwind 4.3.4, Zod 4.6.7,
`@clerk/react` 6.18.6, Vitest 5.1.0, Playwright 1.65.0). Latest at baseline, for reference:

| Package | Latest at baseline |
|---|---|
| Node.js LTS | 26.13.1 (local machine has 25.3.0, a non-LTS release) |
| react / react-dom | 19.3.1 |
| vite | 8.3.8 |
| typescript | 7.0.2 |
| tailwindcss | 4.3.5 |
| react-router | 8.5.1 |
| @tanstack/react-query | 5.107.1 |
| react-hook-form | 7.92.0 |
| zod | 4.6.7 |
| @clerk/react | 6.18.7 (the older `@clerk/clerk-react` is at 5.61.3) |
| lucide-react | 1.72.0 |
| react-markdown / rehype-sanitize | 10.1.0 / 6.0.0 |
| vitest | 5.1.0 |
| @testing-library/react | 16.3.3 |
| @playwright/test | 1.65.0 |

TypeScript 7 is a major rewrite. Phase 9 must confirm that the toolchain
(Vite, Vitest, ESLint) supports it before adopting it, and fall back to the latest
5.x line if not; the decision goes into an ADR.

## CI actions (latest releases at baseline)

| Action | Version |
|---|---|
| actions/checkout | v7.0.1 |
| astral-sh/setup-uv | v10.3.3 |
| actions/setup-node | v7.1.0 |
| pnpm/action-setup | v6.1.1 |
