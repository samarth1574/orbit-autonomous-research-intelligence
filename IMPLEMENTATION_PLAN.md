# ORBIT — Implementation Plan

This plan breaks ORBIT into phases with acceptance criteria, status and
dependencies. The requirements themselves live in
[`docs/project-brief.md`](docs/project-brief.md); current progress lives in
[`PROJECT_STATUS.md`](PROJECT_STATUS.md).

**Status values:** `Not started` · `In progress` · `Done` (acceptance criteria
verified, committed and pushed) · `Blocked`

A phase is only `Done` when every acceptance criterion has been checked by
running something, not by the existence of files.

## Phase overview

| Phase | Name | Status | Depends on |
|---|---|---|---|
| 0 | GitHub and local foundation | Done | — |
| 1 | Architecture and contracts | Done | 0 |
| 2 | Backend foundation | Done | 1 |
| 3 | Database and identity | Done (backend) | 2 |
| 4 | Document ingestion and RAG | Done | 3 |
| 5 | AI model/provider layer | Done | 2 (embedding interface shared with 4) |
| 6 | Autonomous research graph | Done | 4, 5 |
| 7 | Intelligence and provenance | Done | 6 |
| 8 | Persistence and streaming | Done | 6 |
| 9 | Frontend foundation and SaaS experience | In progress (parallel) | 3 (auth), 1 (API contracts) |
| 10 | Intelligence frontend | In progress (parallel) | 7, 8, 9 |
| 11 | Guardrails and evaluation | Not started | 6–10 |
| 12 | Production and release | Not started | 11 |
| 13 | Independent final audit | Not started | 12 |

## Environment prerequisites

| Requirement | Needed from | Notes |
|---|---|---|
| git + GitHub CLI (authenticated) | Phase 0 | Verified in Phase 0 |
| Python 3.12+ | Phase 2 | Exact version pinned in Phase 1 after checking official support |
| Node.js LTS + pnpm | Phase 3 (auth shell), Phase 9 | Pin with `.nvmrc` and `engines` |
| Docker (Docker Desktop, OrbStack or Colima) | Phase 3 | PostgreSQL + pgvector via Compose; unit tests must not need Docker |
| Free disk space | Phase 3 | Docker images, dependencies and browser test binaries need several GB |
| Clerk development instance keys | Phase 3 | Owner places them in local `.env`; never in chat or git |
| LLM / embedding provider keys | Phase 5 (optional) | Deterministic provider keeps everything runnable without keys |

## Checkpoint procedure (every phase)

1. Verify files exist locally.
2. Run the relevant tests and checks.
3. Inspect changed files (`git status --short`, `git diff --check`, `git diff --cached`).
4. Run `scripts/scan-secrets.sh`.
5. Update `PROJECT_STATUS.md` and this file.
6. Commit with a descriptive Conventional Commit message, staging explicit paths.
7. Push to `origin/main`.
8. Verify the remote commit (`scripts/repo-health-check.sh`).

---

## Phase 0 — GitHub and local foundation

**Status:** Done (verified 2026-11-13) · **Depends on:** —

Deliverables: GitHub repository, local clone, foundation files, secrets scan,
repository health check.

Acceptance criteria:

- [x] Environment inspected: OS, git, GitHub CLI, authentication, target paths, tooling
- [x] Remote repository `orbit-autonomous-research-intelligence` exists and the authenticated account has push rights
- [x] Local clone on persistent local disk, `origin` correct, branch `main`
- [x] Foundation files: `.gitignore`, `.env.example`, `README.md`, `LICENSE`, `PROJECT_STATUS.md`, `IMPLEMENTATION_PLAN.md`, `CONTRIBUTING.md`
- [x] Original brief preserved in `docs/project-brief.md` for context recovery
- [x] Secrets scanner written and tested against planted fake secrets
- [x] Secrets scan clean before the first push
- [x] Initial commit `chore: initialize ORBIT repository` created (`2d02cdc`)
- [x] Initial commit pushed and visible on the remote
- [x] Repository description set on GitHub
- [x] Repository visibility: private during development (owner decision, 2026-11-13)
- [x] Repository health check written, tested and committed
- [x] Repository health check passing against the remote after the push

## Phase 1 — Architecture and contracts

**Status:** Done (2026-11-13) · **Depends on:** Phase 0

Deliverables:

- `docs/architecture.md` — system context, component diagram, data flow, deployment view
- `docs/database-design.md` — entities, relationships, indexes, workspace scoping, JSONB usage
- `docs/api-design.md` — REST contract, error envelope, auth and ownership rules per endpoint, SSE event schema
- `docs/research-engine.md` — LangGraph state, all 20 pipeline nodes, edges, per-mode budgets, stopping logic
- `docs/security-model.md` — trust boundaries, threat model, prompt-injection, SSRF, upload, secret handling
- `docs/decisions/` — ADRs (at least: monorepo layout, durable execution and queue, auth provider, model-provider abstraction, Python/JS dependency tooling, PDF parser licensing)
- `docs/known-limitations.md`
- Dependency baseline chosen from official documentation of current stable releases

Acceptance criteria:

- [x] Every core entity in the brief (Part 4.2) is either modelled or explicitly merged/deferred with a reason
- [x] Every private table has an enforceable workspace relationship
- [x] Every endpoint lists its authentication and workspace-ownership rule
- [x] Research graph defines hard limits for Quick, Standard and Deep
- [x] Security model covers every item in brief Part 11
- [x] Docs are internally consistent on shared names, enums and limits (cross-checked; see PROJECT_STATUS.md)

## Phase 2 — Backend foundation

**Status:** Done (2026-11-13) · **Depends on:** Phase 1

Deliverables: `backend/` package with lockfile, FastAPI app factory, typed
settings with environment validation, structured logging with redaction,
consistent error envelope, `GET /api/health` and `GET /api/ready`, SQLAlchemy
engine/session lifecycle, Alembic initialised, lint and type-check config,
pytest suite, backend CI workflow.

Acceptance criteria:

- [x] `pytest` passes without Docker or network access (51 tests)
- [x] Lint and type check (mypy strict) pass with no suppressions added to silence real errors
- [x] Production settings refuse to start when required configuration is missing or dev auth is enabled
- [x] Error responses never include stack traces, secrets, database URLs or filesystem paths
- [x] Readiness reports dependency state without leaking connection details
- [x] CI runs backend lint, type check and tests and fails on any failure (first run green)

## Phase 3 — Database and identity

**Status:** Done (2026-11-13); Clerk sign-in is integrated in the frontend (Phase 9) but not yet exercised with real keys · **Depends on:** Phase 2

Deliverables: Docker Compose PostgreSQL + pgvector with health check and
volume, initial migrations (users, workspaces, memberships), Clerk JWT
verification (signature via JWKS, `exp`, `nbf`, `iss`, `azp`/audience, `sub`),
development identity gated on an explicit dev/test setting, idempotent
user/workspace provisioning, workspace-scoped data-access layer,
`GET /api/auth/me`, minimal frontend shell with ClerkProvider and a protected
route to prove the end-to-end flow.

Acceptance criteria:

- [x] Migrations upgrade and downgrade cleanly on an empty database (tested; plus a model/migration drift test)
- [x] Concurrent first logins create exactly one user and one personal workspace (5 parallel sessions)
- [x] Invalid, expired, wrong-issuer and wrong-party tokens are rejected (tested, plus HS256/none, tampering, unknown kid, rotation, JWKS outage)
- [x] IDOR tests: foreign and unknown resources return the same response (implemented with the first private resources in Phase 4)
- [x] Browser-supplied `user_id`/`workspace_id` are never used for authorization (principal derived from the verified identity only)
- [x] Dev identity cannot be enabled in production (tested)

## Phase 4 — Document ingestion and RAG

**Status:** Done (2026-11-13) · **Depends on:** Phase 3

Deliverables: upload API with size limits and content-based type detection;
PDF (page-aware), TXT, Markdown and DOCX parsing; normalization, empty-content
filtering, configurable chunking with overlap, content-hash deduplication;
embedding interface with a deterministic embedder; pgvector storage and index;
PostgreSQL full-text search; Reciprocal Rank Fusion; optional reranker
interface; backend-owned evidence/citation registry; deterministic retrieval
evaluation dataset and metrics (Recall@K, Precision@K, MRR, NDCG).

Acceptance criteria:

- [x] Every chunk traces back to document, page/section, workspace and source (char offsets into the normalized document text)
- [x] There is no code path that runs a vector or keyword query without a workspace filter (tested for all four strategies across two workspaces)
- [x] Files whose content does not match an allowed type are rejected regardless of extension (plus DOCX zip-bomb limits)
- [x] Semantic, keyword, hybrid and reranked strategies are selectable and tested (`POST /api/retrieval/search`)
- [x] Retrieval metrics are computed from the dataset and reported as measured (`evals/baselines/`), gated in CI
- [x] IDOR suite for documents (carried over from Phase 3): foreign and unknown IDs return identical `404`s; foreign deletes are refused

## Phase 5 — AI model/provider layer

**Status:** Done (2026-11-13; built in parallel with Phases 3–4) · **Depends on:** Phase 2

Deliverables: provider interface with capability flags; Anthropic, OpenAI,
OpenAI-compatible and deterministic adapters; per-role model configuration
(planner, synthesis, verification, embedding, reranker); structured output
with schema validation and bounded repair; timeouts, retries with backoff and
an error taxonomy; model benchmark harness skeleton.

Acceptance criteria:

- [x] Research code depends only on the interface, never on a provider SDK
- [x] Deterministic provider output is labelled (embedding model recorded per chunk, in retrieval responses and evaluation runs; research artifacts carry `generation_mode` from Phase 6)
- [x] Missing or failing providers produce explicit errors, never silent success (error taxonomy + tests)
- [x] Live-provider tests report SKIPPED when credentials are absent

## Phase 6 — Autonomous research graph

**Status:** Done (2026-11-13) · **Depends on:** Phases 4, 5

Deliverables: bounded LangGraph state graph implementing the 20-step pipeline;
validated planner (max steps, allowed tools only); tool registry and adapters
(web search, Semantic Scholar/arXiv, URL extraction, knowledge-base and document
search); evidence normalization and deduplication; claim extraction; coverage
and gap analysis; prioritized, bounded follow-up loop; conflict classification
and resolution; claim verification; stopping logic with a recorded reason;
Quick/Standard/Deep budgets.

Acceptance criteria:

- [x] A full deterministic research run completes in tests without network access (knowledge-base + fixture tools)
- [x] Every budget limit (plan revisions, follow-ups, tool calls, sources, runtime, evidence, report length) is enforced and tested — one end-to-end test per limit, plus plan steps, claims verified and model calls (live mode with a scripted model)
- [x] Unsupported tools in a plan are rejected (tested: no allowed tools → `plan_invalid`, safe failure)
- [x] Injected instructions inside retrieved content do not change tool selection — planning never reads retrieved text; the injection fixture is flagged, never mined for claims and absent from the report (tested)
- [x] Different reporting periods or scopes are not classified as contradictions (tested)

## Phase 7 — Intelligence and provenance

**Status:** Done (2026-11-13) · **Depends on:** Phase 6

Deliverables: source quality and diversity scoring, evidence clustering, claim
dependencies, confidence decomposition, provenance graph (nodes and edges),
research coverage, reproducibility metadata, structured report (title + 15 sections),
Markdown and JSON export.

Acceptance criteria:

- [x] Every citation resolves Citation → Evidence → Source → document or URL (tested)
- [x] A report cannot be marked citation-validated if any link fails (tested: one broken registry entry → `citation_validated = false`, guardrail `citations_resolve` failed, report rejected)
- [x] Any report statement can be traced back to its objective step (tested via `GET …/claims/{id}` `provenance_path` and `…/provenance`)
- [x] Scoring heuristics are documented and deterministic for a fixed input (`app/research/analysis.py`; determinism test)

## Phase 8 — Persistence and streaming

**Status:** Done (2026-11-13) · **Depends on:** Phase 6

Deliverables: worker process and durable job queue (choice recorded in an
ADR), LangGraph PostgreSQL checkpointer, persisted research events with
monotonic IDs, SSE endpoint with typed events, `Last-Event-ID` replay,
heartbeats and safe error events, cancellation, restart tests.

Acceptance criteria:

- [x] Closing the browser does not stop a running task (execution lives in the worker; the stream only reads persisted events)
- [x] Reconnecting replays missed events without re-executing work (tested with `Last-Event-ID`)
- [x] Completed tasks, reports and events survive an API and worker restart (all state is in PostgreSQL; results are read back through a separate app instance)
- [x] In-flight recovery is claimed only if a test kills and resumes a worker mid-run — **tested**: resume from checkpoint without duplicating work
- [x] Cancellation semantics are documented and tested (queued → immediate; running → `cancelling` then `cancelled` at the next node)

## Phase 9 — Frontend foundation and SaaS experience

**Status:** Done (2026-11-13) · **Depends on:** Phase 3 (auth), Phase 1 (API contracts)

Deliverables: Vite + React + strict TypeScript, Tailwind, accessible component
primitives, router, TanStack Query, centralized API client with auth and
cancellation, design system, responsive navigation, Dashboard, New Research,
Research Workspace with live timeline, History, Sources, Analytics, Settings,
Vitest + React Testing Library tests.

Acceptance criteria:

- [x] Type check passes with no `any`, `@ts-ignore` or assertion workarounds (strict TS + typescript-eslint strict; responses parsed with Zod)
- [x] Every metric shown comes from the backend; empty and low-sample states exist (analytics `low_sample`, status-aware empty states)
- [x] Switching tasks cancels requests and never shows another task's data (tested: `task-switching.test.tsx`)
- [x] Layouts work on mobile, tablet and desktop; reduced motion respected (checked at 375 px with no horizontal overflow; `prefers-reduced-motion` honoured)

## Phase 10 — Intelligence frontend

**Status:** Done (2026-11-13) · **Depends on:** Phases 7, 8, 9

Deliverables: Research Intelligence panels (coverage, source quality and
diversity, confidence decomposition, conflicts, gaps, stopping, plan evolution,
reproducibility), Provenance Explorer, Claim Detail, Evidence Explorer, Report
Viewer with sanitized Markdown, Export UI.

Acceptance criteria:

- [x] Citation links navigate to the underlying evidence and source (tested: inline citation and registry both open the evidence/source drawer)
- [x] No raw HTML from models or sources is rendered unsanitized (tested: scripts, event handlers, `javascript:` URLs and raw HTML are stripped)
- [x] Exports download the persisted report, not a client-side reconstruction (the UI calls `GET …/export/{format}`; tested)

Playwright specs exist in `frontend/e2e/` but are not yet run in CI (Phase 12).

## Phase 11 — Guardrails and evaluation

**Status:** Done (2026-11-13) · **Depends on:** Phases 6–10

Deliverables: citation checks, claim grounding, prompt-injection protections,
tool-output validation, resource limits, redaction, SSRF and upload hardening,
rate limiting, deterministic evaluation dataset and metrics, live evaluation
(SKIPPED/BLOCKED without credentials), CI gates including gitleaks.

Acceptance criteria:

- [x] Adversarial fixtures (injection, SSRF targets, oversized and disguised uploads) are blocked (tested: `security-v1` 118/118, every gate mandatory; `tests/test_guardrails.py`; `tests/db/test_guardrails_db.py`)
- [x] CI fails when any mandatory gate fails, including evaluation thresholds (the retrieval, security and research suites run as PostgreSQL tests in the backend job; the CLI exits non-zero on a mandatory failure)
- [x] Missing live providers never produce PASS (live suite reports SKIPPED/BLOCKED; tested in `tests/test_eval_cli.py`)

As built: the report validation pipeline (`app/research/validation.py`, 21
checks returning VALID / WARNING / BLOCKED, exports gated), backend-rendered
verification status, tool-output quarantine, read-only capability allowlist,
prompt-boundary escaping, injection signals, termination codes, diagnostics
redaction; `python -m evals` with retrieval-v1/v2, security-v1 and research-v1
datasets, thresholds and baselines ([docs/rag-evaluation.md](docs/rag-evaluation.md)).
gitleaks runs in CI over the full history.

## Phase 12 — Production and release

**Status:** Done (2026-11-13); real deployment blocked on hosting credentials · **Depends on:** Phase 11

Deliverables: Dockerfiles (non-root, health checks, graceful shutdown), full
Compose stack, environment separation, security audit, API contract tests,
Playwright end-to-end tests, performance baseline, deterministic labelled
demo, screenshots of the running app, release report, deployment readiness
notes.

Acceptance criteria:

- [x] `docker compose up --build` brings up a working stack from a clean clone (the CI `containers` job builds both images from the checkout and smoke-tests the Compose stack: health, readiness, web index and an SPA deep link; not run locally — no Docker)
- [x] Security audit has no unresolved high-severity findings ([final engineering audit](docs/final-engineering-audit.md): 5 high found, 5 fixed with tests)
- [x] Demo runs without paid credentials and is labelled as a fixture ([demo script](docs/demo-script.md); deterministic banner checked by a critical guardrail)

As built: task phases and validated status transitions, worker heartbeat and
`/api/system/status`, lease-loss and outage handling, checkpoint resume and
cleanup, API-restart persistence test, Playwright suite (28 tests) run locally
and in CI, non-root Dockerfiles, full Compose stack, deployment guide with a
tested backup/restore, screenshots.

## Phase 13 — Independent final audit

**Status:** Done (2026-11-14) · **Depends on:** Phase 12

Deliverables: traced execution paths, challenged security controls and
benchmarks, verified persistence, removed dead code, fixed confirmed critical
defects, complete test run, feature freeze, final release commit.

Acceptance criteria:

- [x] Zero known critical defects; remaining issues listed in `docs/known-limitations.md` (0 critical, 0 open high; see [the audit](docs/final-engineering-audit.md))
- [x] Full test and evaluation suite passes in CI on the release commit (recorded in [`release/final-quality-report.json`](release/final-quality-report.json) and the CI run for that commit)

## Phase 14 — Document AI extension (post-release)

**Status:** Done (2026-12-03), live model numbers blocked on an API key · **Depends on:** Phase 13

Deliverables: OCR for scanned uploads (PNG, JPEG, TIFF, image-only PDF
pages) with confidence metadata; upload-time image validation; a synthetic
healthcare extraction corpus and gated `extraction-v1` suite (CER/WER, field
precision/recall/F1, hallucination, straight-through, injection resistance);
a rules baseline and a structured-output LLM extractor with two prompt
versions; a model × prompt × effort comparison with latency, tokens and
estimated cost; an OCR settings sweep; per-call latency and cost accounting
in research runs; [docs/document-ai.md](docs/document-ai.md).

Acceptance criteria:

- [x] A scan uploaded through the API is ingested with page-aware chunks and an OCR summary; without OCR it fails with `ocr_unavailable`, never as an empty document (`tests/db/test_documents_db.py`)
- [x] Fake and oversized images are rejected before storage (security-v1 `sec-upload-003`, `-004`, `-012`; 120/120 pass)
- [x] `extraction-v1` passes its thresholds in CI with Ubuntu's Tesseract, and BLOCKED (exit 2) when Tesseract is missing (measured on Homebrew's 5.5.5, Ubuntu 24.04's 5.3.4 and CI's Ubuntu 26.04 5.5.0)
- [x] OCR defaults chosen by a measured sweep, not by guesswork (`python -m evals ocr-sweep`)
- [x] Model rows report SKIPPED without `--live` or a key, never PASS; cost is never guessed for an unpriced model (`tests/test_extraction_eval.py`, `tests/test_extraction.py`)
- [x] A failure found by the analysis is fixed and re-measured: NPI check digits refuse a misread NPI for the rules and for model output (precision 0.963 → 0.967; `tests/test_extraction.py`)
- [x] Review routing is measured per extractor (auto-accept rate and escaped wrong values at fixed OCR-confidence thresholds), reported as informational and not deployed, because its threshold is read off the evaluation corpus ([docs/document-ai.md](docs/document-ai.md#review-routing))
- [ ] Live model comparison numbers (blocked: no API key)

---

## Appendix — Making the repository public

Do this only after Phase 12's security audit and Phase 13's final audit.

1. Confirm no unresolved high-severity security findings.
2. Scan the working tree (`scripts/scan-secrets.sh`) **and the full git history**
   with gitleaks. History matters: a secret removed in a later commit is still
   public once the repository is.
3. Rotate any credential that was ever committed, even briefly.
4. Review README, docs, screenshots and fixtures for personal or private data.
5. Confirm CI is green on `main`.
6. Enable GitHub secret scanning with push protection and Dependabot alerts.
7. Change visibility, either in the GitHub UI
   (**Settings → General → Danger Zone → Change repository visibility**) or with:

   ```bash
   gh repo edit samarth1574/orbit-autonomous-research-intelligence --visibility public --accept-visibility-change-consequences
   ```

8. Add topics and a social preview image; pin the repository on the profile.

Status (2026-12-03): the repository is public. Before the switch: no open
high findings (Phase 13 audit), the working tree and the full history scanned
clean (no credential was ever committed, so nothing to rotate), and CI green
on `main`. Secret scanning and push protection are on (GitHub's default for
public repositories), Dependabot alerts were turned on on 2026-12-04, and
topics are set. Still open: a social preview image and pinning the
repository on the profile. Dependabot security updates (automatic fix pull
requests) are not enabled.
