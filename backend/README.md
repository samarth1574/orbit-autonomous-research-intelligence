# ORBIT backend

FastAPI API and (from Phase 6/8) the research worker. Python 3.12+, managed
with [uv](https://docs.astral.sh/uv/). Design: [`docs/architecture.md`](../docs/architecture.md).

## Setup

```bash
cd backend
uv sync --frozen          # creates .venv from uv.lock
```

## Run the API

```bash
uv run uvicorn --factory app.main:create_app --reload
```

- `GET http://localhost:8000/api/health` — liveness
- `GET http://localhost:8000/api/ready` — readiness (503 until PostgreSQL is reachable)
- `http://localhost:8000/api/docs` — OpenAPI UI (disabled when `APP_ENV=production`)

Configuration comes from environment variables documented in
[`.env.example`](../.env.example). With `APP_ENV=production` the app refuses
to start on unsafe settings (see `app/core/config.py`).

## Quality gate (same as CI)

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest
```

Unit tests need no Docker, database or network access. Database integration
tests (`tests/db/`, marker `db`) run when `ORBIT_TEST_DATABASE_URL` points at a
disposable PostgreSQL + pgvector database, and report **SKIPPED** otherwise.
CI always runs them against a `pgvector/pgvector:pg17` service container and
fails if they are skipped.

## Database

PostgreSQL 16+ with pgvector. Either:

```bash
docker compose up -d db                    # with Docker
scripts/dev-postgres.sh init               # without Docker (Homebrew postgresql@17 + pgvector)
eval "$(scripts/dev-postgres.sh env)"      # exports POSTGRES_* and ORBIT_TEST_DATABASE_URL
```

`dev-postgres.sh` keeps data in `var/pgdata` (git-ignored), listens on
localhost only and generates its password into a mode-600 file. `PG_BIN` can
point at any PostgreSQL install that has pgvector.

## Worker and evaluation

```bash
uv run python -m app.workers                      # job queue worker (document ingestion)
uv run python -m app.evaluation.retrieval --embedding deterministic --reranker lexical
uv sync --extra local-ml                          # local embeddings + cross-encoder
uv run python -m app.evaluation.retrieval --embedding local --reranker local
```

## Migrations

```bash
uv run alembic upgrade head          # apply
uv run alembic upgrade head --sql    # offline SQL, no database needed
```

## Layout

| Path | Purpose |
|---|---|
| `app/main.py` | App factory: middleware, routers, error handlers |
| `app/core/` | Settings, JSON logging, redaction, error envelope, request IDs |
| `app/db/` | Async engine/session lifecycle, declarative base |
| `app/api/` | Routers (health and readiness today) |
| `app/schemas/` | Pydantic response models |
| `app/models/` | ORM models (from Phase 3) |
| `migrations/` | Alembic environment and revisions |
| `tests/` | pytest suite |
