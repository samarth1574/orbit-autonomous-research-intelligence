# ORBIT — Project Status

_Last updated: 2026-11-13_

## Current phase

| Phase | Status |
|---|---|
| 0 — GitHub and local foundation | Done |
| 1 — Architecture and contracts | Done |
| 2 — Backend foundation | Done (CI green) |
| 3 — Database and identity | Done for the backend; Clerk UI ships with Phase 9 |
| 4 — Document ingestion and RAG | Done |
| 5 — Model provider layer | Done (built in parallel) |
| 6 — Research graph | **Next** |
| 7–8 — Intelligence, streaming | Not started |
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

- **Phase 4:** migration `0002_documents` (documents, chunks with
  `vector(384)` + generated `tsvector`, HNSW + GIN indexes, sources, jobs,
  evaluation runs); content-sniffed uploads (PDF/DOCX/Markdown/text, zip-bomb
  limits); page- and section-aware chunking; contextual embeddings; durable
  PostgreSQL job queue and worker (`python -m app.workers`); hybrid retrieval
  (pgvector + FTS + RRF + reranking, `POST /api/retrieval/search`); IDOR suite
  for documents; retrieval evaluation with measured baselines
  (`evals/baselines/`) and a CI gate.
- **Phase 5:** provider layer (Anthropic, OpenAI, OpenAI-compatible,
  deterministic/local embeddings, BM25/cross-encoder rerankers, retries,
  structured output with one repair, scripted test double).

## In progress

- Phase 6 — bounded LangGraph research graph (next, main thread).
- Phases 9–10 — frontend (parallel agent; `frontend/`).

## Last successful test run

- 2026-11-13 — backend: 245 passed, 5 skipped (3 live-provider, 2 local-model
  tests; reported SKIPPED with reasons); includes 23 PostgreSQL integration
  tests on PostgreSQL 17.12 + pgvector 0.8.7; ruff and mypy strict clean
  (98 files).
- 2026-11-13 — retrieval eval (local models): hybrid Recall@5 1.000,
  reranked MRR 0.917 (`evals/baselines/README.md`).

## Environment

| Tool | Status |
|---|---|
| OS | macOS 14.5, Apple silicon |
| Python / uv | 3.13.1 / 0.13.8 |
| PostgreSQL | 17.12 + pgvector 0.8.7 (Homebrew, built from source) via `scripts/dev-postgres.sh` on localhost:54329; CI: `pgvector/pgvector:pg17` |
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
3. Retrieval enables pgvector ≥ 0.8 iterative scans only when available.

## Next exact action

Phase 6: research schema (tasks, steps, events, evidence, claims, links,
conflicts, verifications) and the bounded LangGraph research graph with
Quick/Standard/Deep budgets, tool registry (knowledge base, arXiv/Semantic
Scholar, SSRF-guarded URL extraction), heuristic (deterministic) and
LLM-backed roles, conflict detection, verification and stopping logic.
