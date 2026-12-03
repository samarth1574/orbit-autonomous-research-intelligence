# ORBIT — Project Status

_Last updated: 2026-12-03_

## Current phase

Phases 0–13 are complete (release audited in the
[final engineering audit](docs/final-engineering-audit.md)). Phase 14, a
post-release Document AI extension (OCR, field-extraction evaluation, model ×
prompt comparison with latency and cost), is done; its live model numbers are
blocked on an API key. See [docs/document-ai.md](docs/document-ai.md).

| Phase | Status |
|---|---|
| 0 — GitHub and local foundation | Done |
| 1 — Architecture and contracts | Done |
| 2 — Backend foundation | Done |
| 3 — Database and identity | Done (Clerk sign-in integrated; not exercised with real keys) |
| 4 — Document ingestion and RAG | Done |
| 5 — Model provider layer | Done |
| 6 — Autonomous research graph | Done |
| 7 — Intelligence and provenance | Done |
| 8 — Persistence and streaming | Done |
| 9 — Frontend foundation | Done |
| 10 — Intelligence frontend | Done |
| 11 — Guardrails and evaluation | Done |
| 12 — Production and release | Done (real deployment blocked: no hosting credentials) |
| 13 — Independent final audit | Done (0 critical, 0 open high) |
| 14 — Document AI extension | Done (live model comparison blocked: no API key) |

## Repository

| Item | Value |
|---|---|
| Remote | https://github.com/samarth1574/orbit-autonomous-research-intelligence (public since 2026-12-03, after the checks in the "making the repository public" appendix of `IMPLEMENTATION_PLAN.md`) |
| Local path | `~/Desktop/orbit` (fresh clone; the earlier `~/Orbit` checkout no longer exists) |
| Branch | `main` (milestones pushed to `main`; the local `completion/phase-11-13` branch mirrors it) |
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

- **Phase 11:** report validation pipeline (21 checks, VALID / WARNING /
  BLOCKED, exports gated), backend-rendered verification status, citation
  integrity re-read from the database, tool-output quarantine, read-only
  capability allowlist, escaped prompt boundary, injection signals, structured
  termination codes, diagnostics redaction; `python -m evals` with
  retrieval-v1/v2, security-v1 and research-v1 datasets, thresholds, baselines
  and CI gates.
- **Phase 12:** task phases and validated status transitions, worker heartbeat
  and `/api/system/status`, lease and outage handling, checkpoint resume and
  cleanup, the API-restart test; and the delivery work:
  `scripts/e2e-stack.sh` (migrate, start API + worker + a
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
- **Phase 13:** independent audit of the whole codebase — 5 high, 12 medium,
  9 low findings and 21 false doc claims; all high and low fixed, 11 medium
  fixed and M12 mitigated, every fix with a regression test where practical.
- **Phase 14 (Document AI):** Tesseract OCR for image uploads and image-only
  PDF pages with per-page confidence; upload-time image validation
  (decompression bombs rejected before storage, two new security cases);
  the synthetic `extraction-v1` corpus (30 healthcare documents × 4 capture
  conditions) and gated suite; rules baseline (F1 0.894 overall, 0
  hallucinations, 3/3 injections resisted) and a structured-output LLM
  extractor with two prompt versions; NPI check-digit validation for rules
  and model output (found by the failure analysis); review-routing metrics
  (what a confidence-gated review queue would let through, informational);
  `python -m evals compare` (model × prompt × effort, latency, tokens, cost)
  and `ocr-sweep`; per-call model
  latency and cost in research tasks and the UI; Tesseract in the Docker
  image and CI. Measured on Homebrew's Tesseract 5.5.5, Ubuntu 24.04's 5.3.4
  and CI's Ubuntu 26.04 5.5.0 (the two Ubuntu builds scored identically;
  5.5.0 is re-measured on every CI run).

## Phase 11–13 commit log

| Commit | Milestone |
|---|---|
| `a33a615` | Report validation pipeline, claim grounding, export gating, injection boundary, tool-output quarantine |
| `1607a26` | Task phases, transitions, worker heartbeat, system status (migration `0004_lifecycle`) |
| `8c49a9f`, `90957e7` | Citation-repair, length-fitting, lost-job and DB-outage fixes; security and architecture docs |
| `315569c`, `d88ff83` | Evaluation framework and datasets (retrieval-v2, security-v1, research-v1) |
| `6f130de`, `444531e`, `923144a` | Fixes measured by the suites; baselines re-recorded |
| `1c431a9` … `6c1c73b` | E2E suite, frontend fixes, containers, CI jobs, deployment guide, screenshots |
| `728f08b` | Audit: five high-severity fixes |
| `930044c` | Audit: medium and low fixes |
| release commit | Docs corrected, audit report, final quality report |
| Document AI commit (`git log --grep "Document AI"`) | Phase 14: OCR, extraction evaluation, model comparison, cost accounting |

## Last verification

Recorded command by command in
[`release/final-quality-report.json`](release/final-quality-report.json)
(produced by `scripts/quality_report.py`) and in CI for the release commit:
secrets scan and gitleaks, ruff, mypy strict, backend tests including
PostgreSQL (no DB test skipped; live/local-model tests SKIPPED with reasons),
the evaluation suites (live SKIPPED: no key), frontend typecheck/lint/tests/
build, Playwright E2E, and the container build + Compose smoke test (CI).

Phase 14 (2026-12-03, locally; CI on its commit): ruff, ruff format, mypy
strict (188 files); backend tests with PostgreSQL and
`ORBIT_REQUIRE_TESSERACT=1` (805 passed; 13 live / opt-in / optional-extra
tests skipped); `python -m evals run --category extraction --no-db` (PASS on
Tesseract 5.5.5, on Ubuntu 24.04's 5.3.4 and in CI on Ubuntu 26.04's 5.5.0);
`security-v1` 120/120; frontend
typecheck, lint, 106 tests, build. The release report in `release/` records
the Phase 13 release commit and was not regenerated.

## Not verified (blocked on credentials or infrastructure)

Live LLM research and the live evaluation suites (research and extraction);
the live model × prompt extraction comparison; OCR on real, non-synthetic
scans; real Clerk sign-in and two live identities; Brave and keyless Semantic
Scholar against the real APIs; a cloud deployment; local image builds (no
Docker buildx; CI builds and smoke-tests them). See
[known limitations](docs/known-limitations.md).

## Environment

| Tool | Status |
|---|---|
| OS | macOS 27.2.1, Apple silicon (Phases 0–13 ran on macOS 14.5) |
| Python / uv | 3.12.16 / 0.13.12 locally (CI: 3.13 / 0.13.8) |
| PostgreSQL | 17.12 + pgvector 0.8.7 (Homebrew) via `scripts/dev-postgres.sh` on localhost:54329; CI: `pgvector/pgvector:pg17` |
| Node.js / pnpm | 25.3.0 locally (the project pins Node 26 LTS in `.nvmrc` and CI) / 10.28.0 |
| Docker | Colima without buildx: images and the Compose stack are built and smoke-tested in CI only; a plain container was used to measure Ubuntu's Tesseract 5.3.4 |
| Tesseract | 5.5.5 (Homebrew) locally; 5.5.0 (Ubuntu 26.04 package, `ubuntu-latest`) in CI; 5.3.4 (Ubuntu 24.04) measured in a container; Debian's package in the backend image |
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
8. **Milestones were pushed to `main`** rather than a remote completion
   branch (pushing other branches was not permitted; the user chose `main`).

## Next exact action

Measure live extraction: put `ANTHROPIC_API_KEY` in the environment (or
`.env`) and run `cd backend && uv run python -m evals compare --live --model
anthropic:claude-haiku-5-5 --model anthropic:claude-sonnet-5-5 --markdown
../evals/results/compare.md`, then record the table in
[docs/document-ai.md](docs/document-ai.md). Optional, with credentials: run
`python -m evals run --category live --live`; configure a Clerk
development instance and run the Playwright suite in Clerk mode; deploy
following [docs/deployment.md](docs/deployment.md); then follow the
"making the repository public" appendix in `IMPLEMENTATION_PLAN.md`.
