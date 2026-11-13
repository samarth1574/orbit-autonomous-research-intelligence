# ORBIT — Project Status

_Last updated: 2026-11-13_

## Current phase

| Phase | Status |
|---|---|
| 0 — GitHub and local foundation | Done (verified 2026-11-13) |
| 1 — Architecture and contracts | Done (2026-11-13) |
| 2 — Backend foundation | Done (CI green, 2026-11-13) |
| 3 onward | Not started; Phase 3 is blocked on Docker (see Blockers) |

## Repository

| Item | Value |
|---|---|
| Remote | https://github.com/samarth1574/orbit-autonomous-research-intelligence (private) |
| Local path | `~/Orbit` |
| Branch | `main` |
| Initial commit | `2d02cdc` — `chore: initialize ORBIT repository` |
| Backed up on GitHub | Verified on `origin/main` with `scripts/repo-health-check.sh` after every push |
| Commit identity | `samarth1574` only; no co-author or tool attribution lines |

## Completed

**Phase 0**

- Remote repository confirmed and switched to private; description set.
- Local clone at `~/Orbit`; foundation files; secrets scan
  (`scripts/scan-secrets.sh`) and health check (`scripts/repo-health-check.sh`),
  both tested.
- Pushes from the agent are allowed only as exactly `git push origin main` /
  `git push -u origin main` (git-ignored `.claude/settings.local.json`).
- **History rewrite (2026-11-13, owner's request):** co-author trailers were
  removed from the Phase 0 commit messages. Only the messages changed; trees,
  dates, author and committer are identical. Hashes changed
  `25444b8 → 2d02cdc`, `b4993f0 → 5dc8df6`, `4297e68 → 2c75484`. A clone
  made before the rewrite must be re-cloned or reset to `origin/main`.

**Phase 1**

- `docs/architecture.md`: context, components, module layout, key flows,
  isolation model, conventions, decision index.
- `docs/database-design.md`, `docs/api-design.md`, `docs/research-engine.md`,
  `docs/security-model.md`, `docs/known-limitations.md`,
  `docs/dependency-baseline.md`.
- `docs/decisions/` README plus ADRs 0001–0008.
- Cross-document consistency pass on shared identifiers: `stop_reason`,
  per-task SSE sequence IDs, task statuses (including transient
  `cancelling`), plan-revision storage, `X-Dev-User` dev identity header,
  production startup refusals, and rate-limit values (API design is
  authoritative). All relative links resolve. The pass covered these shared
  names and numbers, not a line-by-line review of every document.
- Dependency baseline checked against PyPI, npm, GitHub and nodejs.org.

**Phase 2**

- `backend/`: uv project with `uv.lock` (46 packages, 7-day supply-chain
  cooldown), FastAPI app factory, typed settings with production refusals,
  JSON logging with redaction, consistent error envelope, request IDs,
  `/api/health`, `/api/ready`, async SQLAlchemy engine/session lifecycle,
  Alembic (async env, offline mode), backend README.
- `.github/workflows/ci.yml`: secrets scan + backend lint, format, mypy strict
  and tests.
- Fixed while testing: the secrets scan and the log redactor both missed
  credentials in URLs with an empty user (e.g. `redis://:<password>@host`); both
  now catch it, with tests. Documented placeholders (`[REDACTED]`,
  `{REDACTED}`) are allowlisted narrowly.

## In progress

- Nothing. Phase 3 is blocked on Docker and Clerk keys.

## Last successful test run

- 2026-11-13 — `scripts/repo-health-check.sh`: OK.
- 2026-11-13 — `scripts/scan-secrets.sh`: clean; re-tested against planted
  credentials (both caught) and placeholders (allowed).
- 2026-11-13 — backend: 51 tests pass; ruff, ruff format and mypy (strict)
  clean. Not yet run against a live PostgreSQL (needs Docker).
- 2026-11-13 — GitHub Actions CI on `6226793`: success (repository checks
  and backend lint, format, mypy strict, tests).

## Environment (inspected 2026-11-13)

| Tool | Status |
|---|---|
| OS | macOS 14.5, Apple silicon (arm64) |
| git / GitHub CLI | 2.39.3 / 2.92.0, authenticated as `samarth1574` |
| Python | 3.13.1 (Homebrew) |
| uv | 0.13.8. A Homebrew install was started; this session used a copy in its own scratch environment |
| Node.js | 25.3.0 with npm and pnpm (not LTS; LTS is 26.13.1) |
| Docker | **Not installed** |
| gitleaks | Not installed |
| Free disk space | **About 6.7 GB (97% used)**; the backend virtualenv uses about 150 MB |

## Deviations from the brief

1. **Remote repository pre-existed**; it was not re-created.
2. **Local path is `~/Orbit`** rather than `~/Projects/orbit`.
3. **Visibility** was switched from public to private before the first push.
4. **Module layout** adds `app/auth/`, `app/providers/` and `app/tools/` to
   the suggested structure (reasons in `docs/architecture.md` §4).
5. **Durable execution uses a PostgreSQL job queue, not Redis** (ADR 0002).

## Blockers and risks

1. **Docker is not installed.** Required from Phase 3 (PostgreSQL + pgvector).
   Phases 1, 2 and 5 can proceed without it. Options: Docker Desktop,
   OrbStack or Colima.
2. **Low disk space** (about 6.7 GB free). Free space before Phase 3.
3. **Credentials needed later:** a Clerk development instance (Phase 3);
   optional LLM/embedding/search keys (Phase 5+). The owner adds them to the
   local `.env`; they are never shared in chat or committed.
4. **Node.js 25 is not LTS.** Pin the LTS in Phase 9.

## Next exact action

1. Phase 3 needs Docker (PostgreSQL + pgvector) and a Clerk development
   instance. Without them, the next phase that can proceed is Phase 5 (the
   model provider layer, using the deterministic provider and mocked HTTP),
   run ahead of order only with the owner's agreement.
