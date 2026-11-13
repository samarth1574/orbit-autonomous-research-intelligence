# ORBIT — Known Limitations

_Last updated: 2026-11-13 (Phase 2)._ Update this file at the end of every
phase. Nothing is hidden here: if a behaviour is not tested, it is listed
under "Unverified behaviour".

## Environment blockers

| Blocker | Impact | Unblocks with |
|---|---|---|
| Docker is not installed on the development machine | PostgreSQL + pgvector cannot run locally; Phases 3, 4, 8 and 12 cannot be verified | Docker Desktop, OrbStack or Colima |
| About 6.7 GB free disk (97% used) | Docker images, dependencies and browser test binaries may not fit | Free space before Phase 3 |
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
- **Test client deprecation warning.** Starlette warns that `httpx` with its
  TestClient is deprecated in favour of `httpx2`; the replacement will be
  evaluated before it is adopted (dev-only dependency).
- **CI actions are pinned to release tags**, not commit SHAs; SHA pinning is
  part of the Phase 11 supply-chain hardening.

## Unverified behaviour

Only the Phase 2 backend foundation is implemented: settings validation and
production refusals, JSON logging with redaction, the error envelope, request
IDs, `/api/health` and `/api/ready`, all covered by tests. Readiness has been
tested against an *unreachable* database only; a check against a live
PostgreSQL waits for Docker (Phase 3). Everything else in the design documents
is unverified. Entries move out of this list only when a test proves them.

| Behaviour | Planned proof | Phase |
|---|---|---|
| Workspace isolation across every private endpoint and retrieval | Two-user IDOR suite | 3–4 |
| Hybrid retrieval quality | Recall@K, MRR, NDCG on the deterministic dataset | 4 |
| Budget enforcement for every limit | One test per limit | 6 |
| Prompt-injection resistance | Injection fixtures | 6, 11 |
| SSE replay without duplicate execution | Reconnect test with `Last-Event-ID` | 8 |
| Task persistence across API and worker restarts | Restart test | 8 |
| In-flight resume after worker crash | Kill-and-resume test | 8 |
