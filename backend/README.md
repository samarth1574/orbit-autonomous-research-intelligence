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

Tests need no Docker, database or network access.

## Migrations

```bash
uv run alembic upgrade head          # needs PostgreSQL (Phase 3)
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
