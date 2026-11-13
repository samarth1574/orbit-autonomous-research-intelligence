# ORBIT — Project Status

_Last updated: 2026-11-13_

## Current phase

| Phase | Status |
|---|---|
| 0 — GitHub and local foundation | Done |
| 1 — Architecture and contracts | Done |
| 2 — Backend foundation | Done |
| 3 — Database and identity | Done (Clerk sign-in integrated in the UI; not yet exercised with real keys) |
| 4 — Document ingestion and RAG | Done |
| 5 — Model provider layer | Done |
| 6 — Autonomous research graph | Done |
| 7 — Intelligence and provenance | Done |
| 8 — Persistence and streaming | Done |
| 9 — Frontend foundation | Done |
| 10 — Intelligence frontend | Done |
| 11 — Guardrails and evaluation | **In progress** — guardrails and evaluation suites merged; final gate pending |
| 12 — Production and release | **In progress** — lifecycle, system status, E2E suite (28 passing), containers and CI jobs merged; CI jobs and containers unverified until CI runs; real deployment blocked (no platform credentials) |
| 13 — Independent final audit | Not started |

## Repository

| Item | Value |
|---|---|
| Remote | https://github.com/samarth1574/orbit-autonomous-research-intelligence (private until the Phase 12–13 audit) |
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
- **Phase 3:** identity schema (`0001_identity`), Clerk JWT verification
  (RS256, JWKS cache with rate-limited refetch, `exp`/`nbf`/`iat`/`iss`/`sub`/`azp`),
  gated dev identity, idempotent provisioning, per-user rate limit, PostgreSQL
  integration tests in CI (fail if skipped).
- **Phase 4:** `0002_documents`; content-sniffed uploads; page- and
  section-aware chunking with contextual embeddings; durable PostgreSQL job
  queue and worker; hybrid retrieval (pgvector HNSW + FTS + RRF + reranking);
  retrieval evaluation with measured baselines and a CI gate.
- **Phase 5:** provider layer (Anthropic, OpenAI, OpenAI-compatible,
  deterministic/local embeddings, BM25/cross-encoder rerankers, retries,
  structured output with one repair, scripted test double).
- **Phase 6:** `0003_research` (tasks, steps, events, evidence, claims, links,
  conflicts, verifications, reports, citations, provenance); a 20-node
  LangGraph graph with a cancellation/deadline/error guard on every node;
  Quick/Standard/Deep budgets under hard caps; allowlisted tool registry
  (knowledge base, documents, arXiv, Semantic Scholar, Brave web search,
  SSRF-guarded URL extraction with DNS pinning) plus a synthetic fixture corpus;
  deterministic heuristic roles and LLM roles (untrusted-evidence wrapper,
  label-only evidence references, quote verification); prompt-injection
  flagging; claim dedup (hash + cosine ≥ 0.92); bounded follow-up loop with
  recorded stop reasons.
- **Phase 7:** source quality and diversity, coverage and gaps, rule-based
  conflict detection (scope and period compared first), verification rule
  table, confidence decomposition, provenance graph, backend citation
  registry (numbers minted by first appearance), nine report guardrails with
  one repair attempt, a title + 15-section report, Markdown and JSON export.
- **Phase 8:** research API (create with idempotency key and rate limits,
  list, detail, evidence, claims, conflicts, report, quality, provenance,
  cancel, export, analytics, evaluations, modes); SSE from persisted events
  (`Last-Event-ID` replay, LISTEN/NOTIFY wake-up, heartbeats); LangGraph
  PostgreSQL checkpointer; checkpoint resume of a crashed run.
- **Phases 9–10:** React 19 + strict TypeScript app (Clerk or dev auth,
  TanStack Query with abortable requests, Zod-validated responses, SSE client
  with replay): Dashboard, New Research (server-enforced mode budgets),
  Research Workspace with live timeline, intelligence panels, Report Viewer
  with sanitized Markdown and a citation → evidence → source drawer, Claim
  Detail, Evidence Explorer, Provenance Explorer, History, Sources,
  Analytics, Settings. ADR 0009 records the toolchain.

- **Phase 12:** `scripts/e2e-stack.sh` (migrate, start API + worker + a
  production web build, wait for readiness; used locally and in CI) and a
  28-test Playwright suite: the full journey (dev sign-in → research → live SSE
  timeline → plan/evidence/claims/conflicts/intelligence/provenance/claim
  detail → report and citation drawer → Markdown/JSON export equal to the
  persisted report → history → reload → analytics → settings → sign-out),
  negative paths (auth, API down, unknown/malformed ids, cross-workspace),
  untrusted uploads (prompt injection, HTML/script), stale state, and a
  responsive/accessibility pass at 1440/768/375 px. Defects found by the run
  and fixed (each with a test): a reload silently switched the dev identity
  back to `dev-alice` and dev mode had no sign-out; the evidence drawer did
  not return focus to its opener; report citation buttons were remounted on
  every re-render (focus lost); malformed task/claim ids showed a generic
  error instead of not-found; horizontal overflow at 768 px (history filters)
  and 375 px (sr-only chart table, table cells, implicit grid tracks, long
  URLs in reports); task tabs scrolled the page on phones; deterministic claim
  extraction merged paragraphs and markup of uploaded documents into one
  multi-line claim, which broke the key-findings list and failed the run with
  `guardrail_failed`. Dev-mode sign-in/sign-out page;
  `backend/Dockerfile` (uv, locked, non-root, one image for API and worker,
  health check), `frontend/Dockerfile` (static build on unprivileged nginx with
  SPA fallback), `.dockerignore` files, full-stack `docker-compose.yml`
  (db → migrate → api/worker → web); CI jobs `e2e`, `containers` (build +
  Compose smoke test) and `gitleaks` (pinned 8.30.1, checksum-verified);
  [deployment guide](docs/deployment.md) with a backup/restore that was
  actually run; documentation screenshots (`docs/screenshots/`, regenerated by
  `pnpm screenshots`).

## Phase 11–12 progress log

| Commit | Milestone | Verified | Pushed |
|---|---|---|---|
| `a33a615` | Report validation pipeline, claim grounding, verification alignment, citation integrity, export gating, injection boundary, tool-output quarantine, termination codes | backend 633 passed / 13 skipped and frontend 65 passed in a clean worktree; CI green | `main` |
| `1607a26` | Task phases, validated status transitions, worker heartbeat, `GET /api/system/status`, Settings card (migration `0004_lifecycle`) | clean worktree 649 passed / 13 skipped; frontend 67; CI green | `main` |
| `8c49a9f` | Fixes: `[E#]` markers no longer stripped by repair; exact length fitting; exhausted jobs reaped (`worker_lost`); API-restart test | clean worktree 655 passed / 13 skipped; CI green | `main` |
| `90957e7` | Worker survives database interruptions; `docs/security.md`; architecture lifecycle and resilience table | 661 passed / 8 skipped | `main` |
| `080ca9c` | `docs/interview-questions.md`, `docs/demo-script.md` | docs only | `main` |

Branch note: pushes go to `main` only (the user chose this on 2026-11-13 after
a push of `completion/phase-11-13` was not permitted); the local completion
branch is kept in sync with `main`.

## Last successful test run

- 2026-11-13 — **Playwright E2E: 28 passed, 0 failed, 0 skipped**
  (`scripts/e2e-stack.sh`, production web build with CSP, freshly migrated
  database, Chromium 1254, Node 25.3 locally).
- 2026-11-13 — backend: **539 passed, 13 skipped** (live-provider, live-tool and
  local-model tests opt-in; fastembed-dependent tests skip without the
  `local-ml` extra); database suite 48 passed, none skipped; ruff, ruff format
  and mypy strict clean (149 files).
- 2026-11-13 — frontend: typecheck, lint (0 warnings), **87 tests passed**,
  production build OK.
- 2026-11-13 — backup/restore: `pg_dump --format=custom` of the E2E database
  restored with `pg_restore` into a scratch database; row counts identical in
  all 26 tables, indexes identical (78), scratch database dropped
  ([deployment §5](docs/deployment.md#5-backup-and-restore)).

- 2026-11-13 — backend: **533 passed, 8 skipped** (3 live-provider, 3 live
  tool and 2 local-model tests, skipped with reasons); includes the PostgreSQL
  integration suite on PostgreSQL 17.12 + pgvector 0.8.7: full deterministic
  research run, one test per budget limit, broken-citation rejection,
  two-user IDOR checks on every research endpoint, SSE replay, and a worker
  killed mid-graph that resumes from its checkpoint. ruff, ruff format and
  mypy strict clean (148 files).
- 2026-11-13 — local-model tests (`ORBIT_RUN_LOCAL_ML=1`): 2 passed.
- 2026-11-13 — frontend: typecheck, lint (0 warnings), **62 tests passed**,
  production build OK.
- 2026-11-13 — manual end-to-end check in a browser (dev identity,
  deterministic mode, local embeddings): 4 documents uploaded and ingested →
  Standard research completed in ~1 s with 15 sources, 20 evidence items,
  26 claims (18 verified) and 1 conflict, stop reason
  `completion_criteria_met`; report validated (citations validated, all
  guardrails passed, 20 citations); citation drawer, intelligence panels and
  provenance explorer checked; no horizontal overflow at 375 px.
- 2026-11-13 — retrieval eval (local models): hybrid Recall@5 1.000,
  reranked MRR 0.917 (`evals/baselines/README.md`).

## Not yet verified

Real Clerk sign-in; live LLM research (no keys; live tests SKIPPED); the
Brave adapter against the real API; the new CI jobs (`e2e`, `containers`,
`gitleaks`) and therefore the Docker images and `docker compose up` of the full
stack (no Docker locally; they run only in CI); any real deployment (no
platform credentials). See [known limitations](docs/known-limitations.md).

## Environment

| Tool | Status |
|---|---|
| OS | macOS 14.5, Apple silicon |
| Python / uv | 3.13.1 / 0.13.8 |
| PostgreSQL | 17.12 + pgvector 0.8.7 (Homebrew) via `scripts/dev-postgres.sh` on localhost:54329; CI: `pgvector/pgvector:pg17` |
| Node.js / pnpm | 25.3.0 locally (the project pins Node 26 LTS in `.nvmrc` and CI) / 10.28.0 |
| Docker | Not installed (images and the Compose stack are built and smoke-tested in CI only) |
| Playwright | 1.65.0, Chromium 1254 (installed locally for the E2E run) |

## Deviations from the brief

1. Remote repository pre-existed; local path is `~/Orbit`; visibility private.
2. Module layout adds `app/auth/`, `app/providers/`, `app/tools/`;
   verification, provenance and guardrails live in `app/research/` (see
   [architecture §4](docs/architecture.md#4-backend-module-layout)).
3. Durable execution uses a PostgreSQL job queue, not Redis (ADR 0002).
4. **No Docker locally:** PostgreSQL + pgvector runs from local binaries via
   `scripts/dev-postgres.sh`; Docker Compose is provided and validated in CI.
5. **Embeddings default to a local model** (`BAAI/bge-small-en-v1.5`, 384
   dimensions, via fastembed) so semantic retrieval and its evaluation are
   real without API keys; the deterministic hash embedder is for tests/CI.
6. **Phases 5 and 9–10 were built in parallel** with 3–4 (separate
   directories, Phase 1 contracts); each phase was committed on its own.
7. **TypeScript 5.9, not 7** (ADR 0009): typescript-eslint's type-aware rules
   do not support TS 7 yet.

## Blockers and risks

1. Clerk development keys are needed to exercise real sign-in end to end.
2. Live LLM keys are optional; without them research runs in clearly
   labelled deterministic mode.
3. Retrieval enables pgvector ≥ 0.8 iterative scans only when available.

## Next exact action (superseded below when Phase 11 closes)

Merge the evaluation framework (retrieval-v2, security and research suites,
`python -m evals` CLI, thresholds and baselines) and the Phase 12 delivery
work (Playwright E2E run, containers, CI jobs, deployment docs, screenshots),
re-run every gate, then the Phase 13 audit.

## Previous next action

Phase 11: gitleaks in CI, adversarial prompt-injection suite, per-tool rate
limits, upload and SSRF hardening review, the deterministic research
evaluation dataset (citation precision, claim grounding, conflict detection)
with thresholds in CI, and a live evaluation that reports SKIPPED without keys.
