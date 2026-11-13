# ORBIT — Project Status

_Last updated: 2026-11-13_

## Current phase

| Phase | Status |
|---|---|
| 0 — GitHub and local foundation | Done |
| 1 — Architecture and contracts | Done |
| 2 — Backend foundation | Done (CI green) |
| 3 — Database and identity | Done for the backend; Clerk UI ships with Phase 9 |
| 4 — Document ingestion and RAG | **Next** |
| 5 — Model provider layer | In progress, in parallel (independent of 3–4) |
| 6–8 — Research graph, intelligence, streaming | Not started |
| 9–10 — Frontend | In progress, in parallel (built against `docs/api-design.md`) |

Phases 5 and 9–10 run in parallel with 3–4 because they touch separate
directories and depend only on the Phase 1 contracts. Each phase is still
committed on its own once its acceptance criteria pass.

## Repository

| Item | Value |
|---|---|
| Remote | https://github.com/samarth1574/orbit-autonomous-research-intelligence (private) |
| Local path | `~/Orbit` |
| Branch | `main` |
| Backed up on GitHub | Verified with `scripts/repo-health-check.sh` after every push |
| Commit identity | `samarth1574` only; no co-author or tool attribution lines |

## Completed

- **Phase 0:** repository, private visibility, foundation files, secrets
  scan, health check. History rewrite on 2026-11-13 removed co-author
  trailers (hashes `25444b8 → 2d02cdc`, `b4993f0 → 5dc8df6`,
  `4297e68 → 2c75484`).
- **Phase 1:** architecture, database/API/research-engine/security design,
  ADRs 0001–0008, known limitations, dependency baseline.
- **Phase 2:** FastAPI backend (uv, settings with production refusals, JSON
  logging with redaction, error envelope, request IDs, health/readiness,
  async DB lifecycle, Alembic), CI.
- **Phase 3:**
  - Models and migration `0001_identity`: users, workspaces (one personal
    workspace per user, partial unique index), memberships; enables pgvector.
  - Clerk JWT verification (`app/auth/clerk.py`): RS256 only, JWKS cache with
    rate-limited refetch on unknown `kid`, `exp`/`nbf`/`iat`/`iss`/`sub`,
    `azp` against `CLERK_AUTHORIZED_PARTIES`.
  - Gated dev identity (`X-Dev-User`), bearer precedence, identical `401`s.
  - Idempotent, concurrency-safe provisioning (`ON CONFLICT`), `GET /api/auth/me`.
  - Per-user in-process request rate limit (300/min).
  - Database integration tests (`tests/db/`, marker `db`); CI runs them on a
    `pgvector/pgvector:pg17` service and fails if they are skipped.
  - `docker-compose.yml` (db service) and `scripts/dev-postgres.sh` (no Docker).

## In progress

- Phase 4 — document ingestion and hybrid RAG (next, main thread).
- Phase 5 — provider layer (parallel agent; `backend/app/providers/`).
- Phases 9–10 — frontend (parallel agent; `frontend/`).

## Last successful test run

- 2026-11-13 — backend: 87 tests pass including 8 PostgreSQL integration
  tests (local PostgreSQL 16.2 + pgvector 0.6.2); ruff and mypy strict clean
  on Phase 3 code.

## Environment

| Tool | Status |
|---|---|
| OS | macOS 14.5, Apple silicon |
| Python / uv | 3.13.1 / 0.13.8 |
| PostgreSQL | Local 16.2 + pgvector 0.6.2 from the `pgserver` wheel's binaries (see below); CI uses PostgreSQL 17 + pgvector latest |
| Homebrew postgresql@17 + pgvector | Installing; building from source because no macOS 14 bottle exists |
| Docker | Not installed (no longer blocking) |
| Node.js | 25.3.0 (not LTS; LTS 26.13.1) |
| Free disk space | ~14 GB |

## Deviations from the brief

1. Remote repository pre-existed; local path is `~/Orbit`; visibility private.
2. Module layout adds `app/auth/`, `app/providers/`, `app/tools/`.
3. Durable execution uses a PostgreSQL job queue, not Redis (ADR 0002).
4. **No Docker locally:** PostgreSQL + pgvector runs from local binaries via
   `scripts/dev-postgres.sh`; Docker Compose is provided and validated in CI.
5. **Embeddings default to a local model** (`BAAI/bge-small-en-v1.5`, 384
   dimensions, via fastembed) so semantic retrieval and its evaluation are
   real without API keys; the deterministic hash embedder is for tests/CI.
6. **Phases 5 and 9–10 run in parallel** with 3–4 (separate directories).

## Blockers and risks

1. Clerk development keys are needed to exercise real sign-in end to end
   (verification itself is tested with locally generated keys).
2. Live LLM keys are optional; without them research runs in clearly
   labelled deterministic mode.
3. Local pgvector is 0.6.2 (no iterative HNSW scans); code must not require
   pgvector 0.8 features.

## Next exact action

Phase 4: documents/chunks/sources/jobs models and migration, upload with
content sniffing, parsing (PDF/DOCX/MD/TXT), chunking, embeddings, pgvector +
full-text hybrid retrieval with RRF and reranking, IDOR tests, retrieval
evaluation.
