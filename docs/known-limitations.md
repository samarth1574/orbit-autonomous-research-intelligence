# ORBIT — Known Limitations

_Last updated: 2026-11-13 (Phases 3–5)._ Update this file at the end of every
phase. Nothing is hidden here: if a behaviour is not tested, it is listed
under "Unverified behaviour".

## Environment blockers

| Blocker | Impact | Unblocks with |
|---|---|---|
| Docker is not installed on the development machine | No longer blocking: PostgreSQL 17 + pgvector 0.8.7 run from Homebrew binaries via `scripts/dev-postgres.sh`; CI uses a pgvector service container. The Compose file is validated in CI but not run locally | Docker Desktop, OrbStack or Colima (for `docker compose up`) |
| Limited free disk (~14 GB after Homebrew cleanup) | Docker images and browser binaries need several GB | Monitor before Phase 12 |
| No Clerk development instance configured | Real sign-in and JWT verification cannot be tested end to end | Owner adds Clerk keys to local `.env` |
| No model or search provider keys | Only deterministic runs are possible; no live research or live evaluation | Owner adds keys to local `.env` (optional) |
| Node.js 25 installed (not LTS) | Frontend should target the current LTS | Install the LTS before Phase 9 |

## Design-level limitations

- **Redaction is best-effort.** It is pattern-based and can miss secrets in
  unknown formats ([security model §7.6](security-model.md#76-secrets-and-redaction)).
- **Local secret scan is pattern-based.** `scripts/scan-secrets.sh` catches
  known formats only; gitleaks in CI is planned for Phase 11.
- **In-flight task recovery is not supported yet.** A worker crash fails the
  task with `worker_lost`; resume from checkpoint is claimed only after
  Phase 8 tests it.
- **The deterministic provider is not research quality.** It exists for
  tests and the demo, and its output is always labelled.
- **Web search provider is undecided.** Chosen in Phase 6 behind an adapter.
- **One personal workspace per user in v1.** The schema supports memberships,
  but there is no team UI.
- **Rate limits are per API instance** in v1 (concurrency limits are exact).
- **User content leaves the system** when a live model provider is
  configured: objectives, evidence and document chunks are sent to it.
- **PDF export** is out of scope unless a reliable implementation is proven.
- **Full-text search uses the `english` configuration** only; other
  languages get weaker keyword retrieval.
- **No OCR:** scanned PDFs without a text layer fail with `empty_content`;
  encrypted PDFs fail with `encrypted_pdf`.
- **The retrieval evaluation corpus is small and synthetic** (8 documents,
  24 queries). It catches regressions and shows strategy trade-offs; it is not
  a general benchmark. Cross-encoder reranking improved MRR but lowered
  Recall@5 on it (`evals/baselines/README.md`).
- **Local models download on first use** (~150 MB into `var/models`).
- **CI actions are pinned to release tags**, not commit SHAs; SHA pinning is
  part of the Phase 11 supply-chain hardening.

## Unverified behaviour

Implemented and tested so far: backend foundation (Phase 2); identity, Clerk JWT verification and provisioning (Phase 3); document ingestion, hybrid retrieval, workspace isolation of documents and retrieval, the job queue and the retrieval evaluation (Phase 4); the provider layer (Phase 5). **Not yet verified:** real Clerk sign-in end to end (no Clerk instance configured — verification is tested with locally generated keys), and any live LLM call (no keys configured; live tests are SKIPPED). Entries below move out only when a test proves them.

| Behaviour | Planned proof | Phase |
|---|---|---|
| Workspace isolation across research endpoints | Two-user IDOR suite (documents and retrieval are already covered) | 6–8 |
| Budget enforcement for every limit | One test per limit | 6 |
| Prompt-injection resistance | Injection fixtures | 6, 11 |
| SSE replay without duplicate execution | Reconnect test with `Last-Event-ID` | 8 |
| Task persistence across API and worker restarts | Restart test | 8 |
| In-flight resume after worker crash | Kill-and-resume test | 8 |
