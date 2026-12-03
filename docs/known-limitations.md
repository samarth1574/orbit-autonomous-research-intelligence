# ORBIT — Known Limitations

_Last updated: 2026-12-03 (Phases 3–13, Document AI)._ Update this file at the end of every
phase. Nothing is hidden here: if a behaviour is not tested, it is listed
under "Unverified behaviour".

## Environment blockers

| Blocker | Impact | Unblocks with |
|---|---|---|
| The development machine's Docker (Colima) has no `buildx` component | PostgreSQL 17 + pgvector 0.8.7 run from Homebrew binaries via `scripts/dev-postgres.sh`. The images (`backend/Dockerfile`, `frontend/Dockerfile`) use BuildKit features and are not built locally; the CI `containers` job builds both images, checks the backend image's Tesseract and smoke-tests the Compose stack on every push. (Docker was used locally only to measure Ubuntu's Tesseract 5.3.4 in a plain container.) | Install the Docker buildx plugin |
| No hosting platform or managed-database credentials | No real deployment exists; [docs/deployment.md](deployment.md) describes the topology without live URLs | Platform account and credentials |
| Limited free disk (~14 GB after Homebrew cleanup) | Docker images and browser binaries need several GB | Monitor before Phase 12 |
| No Clerk development instance configured | Real sign-in and JWT verification cannot be tested end to end | Owner adds Clerk keys to local `.env` |
| No model or search provider keys | Only deterministic runs are possible; no live research or live evaluation | Owner adds keys to local `.env` (optional) |
| Node.js 25 installed locally (not LTS) | The frontend pins Node 26 LTS (`.nvmrc`, CI); local checks ran on 25.3 | Install Node 26 LTS locally |

## Design-level limitations

- **Redaction is best-effort.** It is pattern-based and can miss secrets in
  unknown formats ([security model §7.6](security-model.md#76-secrets-and-redaction)).
- **Local secret scan is pattern-based.** `scripts/scan-secrets.sh` catches
  known formats only; gitleaks in CI is planned for Phase 11.
- **In-flight recovery resumes from the last LangGraph checkpoint** (tested
  by killing a worker inside `verify_claims`). A node that was mid-way when
  the worker died re-runs from its start (the recovery test checks that no
  evidence or claims are duplicated; idempotency of every node under every
  crash point is not proven). A job whose lease expires on its final attempt
  is failed (`lease_expired`) and its task marked `worker_lost`; the worker
  loop survives database interruptions with capped backoff.
- **The deterministic provider is not research quality.** It exists for
  tests and the demo, and its output is always labelled.
- **Web search uses the Brave Search API** (key required); without a key the
  web tool is unavailable in live mode and fixtures are used in deterministic mode.
- **One personal workspace per user in v1.** The schema supports memberships,
  but there is no team UI.
- **Rate limits are per API instance** in v1 (concurrency limits are exact).
- **User content leaves the system** when a live model provider is
  configured: objectives, evidence and document chunks are sent to it.
- **PDF export** is out of scope unless a reliable implementation is proven.
- **Full-text search uses the `english` configuration** only; other
  languages get weaker keyword retrieval.
- **OCR is Tesseract only** (English data by default, no handwriting, no
  layout model: tables are read as lines). Scans need the `tesseract` binary
  on the worker host (the Docker image includes it); without it they fail
  with `ocr_unavailable`. Encrypted PDFs fail with `encrypted_pdf`.
- **The Document AI corpus is synthetic** (30 generated documents in one
  font, `extraction-v1`). It measures the OCR and extraction pipeline and
  catches regressions; absolute numbers on real scans will differ. Noisy
  photos (field F1 0.848) and 100 dpi faxes (0.641) are documented, advisory
  known gaps ([document-ai.md](document-ai.md#failure-analysis)).
- **Review routing is measured, not deployed.** On the corpus a 0.9
  OCR-confidence gate lets no wrong value through unreviewed, but that cut was
  read off the evaluation documents themselves; the product keeps its 0.6
  low-confidence page flag and does not route documents to review until a
  threshold is calibrated on real, labelled scans
  ([document-ai.md](document-ai.md#review-routing)).
- **No live model extraction numbers yet.** The model × prompt comparison
  (`python -m evals compare --live`) is implemented and tested with scripted
  providers; without an API key every model row is SKIPPED.
- **OCR results vary with the Tesseract build** (Homebrew's 5.5.5 vs Ubuntu's
  5.3.4 and 5.5.0: noisy-photo F1 0.848 vs 0.822, fax 0.633 vs 0.675); thresholds leave room
  for it, baselines record the version.
- **The rules extractor is a baseline**, exact on clean text because the
  corpus uses consistent labels; it is not a general extractor for unseen
  templates.
- **Cost figures are estimates** (provider-reported tokens × list prices
  recorded with their date); models without a known price are reported as
  unpriced, never guessed.
- **The retrieval evaluation corpus is small and synthetic** (8 documents,
  24 queries). It catches regressions and shows strategy trade-offs; it is not
  a general benchmark. Cross-encoder reranking improved MRR but lowered
  Recall@5 on it (`evals/baselines/README.md`).
- **Local models download on first use** (~150 MB into `var/models`).
- **Conflict classification is rule-based** in both modes (scope and period are compared before
  values); no LLM conflict classifier yet.
- **Prompt-injection signals are pattern-based** (nine attack classes, tuned to
  model-directed phrasing so that ordinary research prose is not flagged).
  Paraphrased, encoded or non-English instructions can evade them; the
  architectural controls (planner never sees retrieved text, read-only tool
  allowlist, escaped untrusted blocks, label-only references, backend-rendered
  verification status) do not depend on detection.
- **Verification alignment is checked structurally.** The backend renders each
  finding's status qualifier and limitation and the validator checks they are
  present and current; whether free-form LLM prose around a finding stays
  faithful to it is checked only for assertive wording (a warning-level
  check), not semantically.
- **Reports are fitted to their word budget by dropping trailing items** from
  generated lists (evidence, claim verification, detailed findings,
  conflicts); omitted items stay in the Evidence Explorer and the JSON export
  and the report says how many were omitted.
- **Exports require a validated report** (blocked reports return 409); a
  blocked report stays viewable in the UI with its guardrail results.
- **Deterministic mode uses synthetic fixtures** for academic and web search (clearly labelled
  publishers on example.org/.com domains); live mode uses arXiv, Semantic Scholar and Brave.
- **No per-tool rate limits** (`ToolSpec` has no rate-limit field yet).
- **CI actions are pinned to release tags**, not commit SHAs; SHA pinning is
  part of the Phase 11 supply-chain hardening. Every pinned release is at
  least two weeks old (`pnpm/action-setup` was moved from v6.1.1, 10 days old,
  to v6.1.0 for that reason).
- **The gitleaks job has not run yet.** It scans the full history with the
  default rules plus a small allowlist of documented throwaway CI passwords
  (`.gitleaks.toml`); a first run may surface findings that need review.
- **Uploads live on a shared filesystem** (`STORAGE_DIR`): the API and the
  worker must mount the same volume. Object storage is not implemented.
- **Development identity is kept per browser tab** (`sessionStorage`), so a
  reload keeps the chosen identity and a dev sign-out; a new tab starts as the
  first configured identity. It is not a credential (the API honours it only in
  development/test).
- **Flagged evidence in the report.** Evidence flagged as instruction-like
  (`suspicious_instructions`) is not mined for claims, never reaches the
  narrative, and its text is withheld from the report's *Evidence* section
  ("content withheld: …"). The Evidence Explorer still shows the stored text,
  as research data, without a dedicated "flagged" marker.
- **Report length is enforced by trimming generated lists.** Reports are
  fitted to `max_report_words` before citations are minted (trailing evidence,
  claim-verification, detailed-finding and conflict items are dropped, with a
  note); the narrator itself does not write to a word count, so a budget too
  small for the fixed sections still fails the `length` guardrail.

## Unverified behaviour

Implemented and tested: Phases 2–13 (backend foundation, identity, RAG, providers, the research graph, provenance and reports, durable execution with checkpoint recovery and SSE, the frontend, the report validation pipeline, the evaluation suites, delivery and the audit fixes). **Not yet verified:** real Clerk sign-in end to end (no Clerk instance configured; verification is tested with locally generated keys); live LLM research (no keys; live tests are SKIPPED); the Brave web-search adapter against the real API (mocked only); Semantic Scholar without a key (rate-limited, 429, so its parser is verified against documented sample payloads); a cloud deployment (no hosting credentials). CI runs the backend, frontend, Playwright E2E (28 tests), container build + Compose smoke test and gitleaks jobs on every push (all green). Entries below move out only when a test proves them.

| Behaviour | Planned proof | Phase |
|---|---|---|
| Prompt-injection resistance beyond the planted fixtures | Adversarial injection suite (encoded, multilingual, tool-output) | 11 |
| Live research quality | Live evaluation with a model key (reports SKIPPED without one) | 11 |
| Live model extraction accuracy, latency and cost | `python -m evals compare --live` with a model key | blocked: no key |
| OCR on real (non-synthetic) scans | A consented, de-identified document set | blocked: no real data |
| Real Clerk sign-in | Clerk development instance + Playwright | 12 (blocked: no Clerk instance) |
| Browser end-to-end flows in CI | CI `e2e` job (the same suite passed locally) | 12 (pending first CI run) |
| Docker images and the Compose full stack | CI `containers` job: build, health checks, smoke test | 12 (pending first CI run) |
| Real deployment | Deploy the topology in docs/deployment.md | blocked: no platform credentials |

Proven in Phase 12 (moved out of this table): browser end-to-end flows against
the real stack — full journey, exports equal to the persisted report,
cross-workspace isolation in the UI, prompt-injection and HTML uploads,
reload during a run, responsive layout at 1440/768/375 px (run locally, 28/28
passed); backup and restore with identical row counts.

Proven earlier: workspace isolation on
every research endpoint (two-user IDOR suite), one test per budget limit,
SSE replay with `Last-Event-ID`, persistence across an API and worker restart,
and in-flight resume after a worker crash.
