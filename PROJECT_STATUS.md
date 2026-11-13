# ORBIT — Project Status

_Last updated: 2026-11-13_

## Current phase

**Phase 0 — GitHub and local foundation** · Done (verified 2026-11-13)

Next: **Phase 1 — Architecture and contracts** · Not started

## Repository

| Item | Value |
|---|---|
| Remote | https://github.com/samarth1574/orbit-autonomous-research-intelligence |
| Local path | `~/Orbit` |
| Branch | `main` |
| Initial commit | `2d02cdc` — `chore: initialize ORBIT repository` |
| Visibility | Private (changed from public on 2026-11-13 at the owner's request) |
| Description | Set on GitHub to the description in the brief |
| Backed up on GitHub | Yes — verified on `origin/main` with `scripts/repo-health-check.sh` after every push |
| Commit identity | `samarth1574` only; no co-author or tool attribution lines |
| Latest commit | Run `git log -1`; `scripts/repo-health-check.sh` confirms it matches GitHub |

## Completed

- Environment inspected (see below).
- Remote repository confirmed: exists, was empty, and the authenticated GitHub
  CLI account `samarth1574` has admin rights.
- Local clone at `~/Orbit` with `origin` pointing at the remote; branch `main`.
- Foundation files created: `.gitignore`, `.gitattributes`, `.env.example`,
  `README.md`, `LICENSE` (MIT), `PROJECT_STATUS.md`, `IMPLEMENTATION_PLAN.md`,
  `CONTRIBUTING.md`, `docs/project-brief.md`.
- `scripts/scan-secrets.sh` written and tested in a scratch repository: every
  planted fake secret was detected, no matched values were printed, and
  placeholders and kebab-case words were not flagged.
- Initial commit `2d02cdc` created from explicitly staged paths after a clean
  secrets scan and `git diff --cached --check`.
- Repository set to private and its description set, via the GitHub CLI.
- `scripts/repo-health-check.sh` written, tested and committed.
- First push: the agent's initial push was blocked by its permission policy.
  The owner then allowed exactly `git push origin main` and
  `git push -u origin main` for this project (in the git-ignored
  `.claude/settings.local.json`; force pushes still need approval). Pushed and
  verified on 2026-11-13.
- **History rewrite (2026-11-13, owner's request):** co-author trailers were
  removed from the three Phase 0 commit messages. Only the messages changed;
  file trees, dates, author and committer are identical. Force-pushed with
  `--force-with-lease`. Hashes changed `25444b8 → 2d02cdc`,
  `b4993f0 → 5dc8df6`, `4297e68 → 2c75484`. A clone made before the rewrite
  must be re-cloned or reset to `origin/main`.

## In progress

- Nothing. Phase 1 has not started.

## Last successful test run

- 2026-11-13 — `scripts/scan-secrets.sh` self-test in a scratch repository: pass.
- 2026-11-13 — `scripts/scan-secrets.sh` on this repository before the first
  commit: clean.
- 2026-11-13 — `scripts/repo-health-check.sh --offline`: failure paths verified
  (uncommitted file, wrong remote, planted secret, bad argument).
- 2026-11-13 — `scripts/repo-health-check.sh` (online, after the push): OK,
  all 8 checks pass; local `HEAD` matches `origin/main`.
- 2026-11-13 — after the history rewrite: health check OK; GitHub API shows
  every commit authored and committed by `samarth1574`, no attribution lines,
  and `samarth1574` as the only contributor.

## Environment (inspected 2026-11-13)

| Tool | Status |
|---|---|
| OS | macOS 14.5, Apple silicon (arm64) |
| git | 2.39.3 |
| GitHub CLI | 2.92.0, authenticated as `samarth1574` (scopes: repo, workflow, read:org, gist) |
| Python | 3.13.1 (Homebrew) |
| Node.js | 25.3.0 with npm and pnpm (25 is not an LTS release) |
| Homebrew | Installed |
| Docker | **Not installed** |
| uv | Not installed |
| gitleaks | Not installed |
| Free disk space | **About 6.7 GB (97% used)** |

## Deviations from the brief

1. **Remote repository pre-existed.** The owner created it before Phase 0
   started; it was not re-created.
2. **Local path is `~/Orbit`**, the folder this work session is bound to, rather
   than `~/Projects/orbit` (which did not exist). Git stores no absolute paths,
   so the folder can be moved later without affecting the repository.
3. **Visibility.** The repository was created public; it was switched to
   private before the first push, as the brief requires. Steps for going public
   after the final audit are in `IMPLEMENTATION_PLAN.md` (appendix).

## Blockers and risks

1. **Docker is not installed.** Required from Phase 3 (PostgreSQL + pgvector via
   Docker Compose). Phases 1 and 2 can proceed without it. Options: Docker
   Desktop, OrbStack or Colima.
2. **Low disk space.** Docker, dependencies and browser test binaries will need
   several more GB. Free space before Phase 3.
3. **Node.js 25 is not LTS.** Pin the current LTS for the frontend in Phase 9.
4. **Credentials needed later:** a Clerk development instance (Phase 3) and
   optionally LLM/embedding keys (Phase 5+). The owner adds them to the local
   `.env`; they are never shared in chat or committed.
5. **No dedicated secret scanner locally.** The dependency-free pattern scanner
   is used for now; gitleaks is added to CI no later than Phase 11.

## Next exact action

Start Phase 1 — Architecture and contracts:

1. Check official documentation for current stable versions of the planned
   stack and record the dependency baseline.
2. Write `docs/architecture.md`, `docs/database-design.md`,
   `docs/api-design.md`, `docs/research-engine.md` and
   `docs/security-model.md`.
3. Record ADRs in `docs/decisions/` and start `docs/known-limitations.md`.
4. Check the docs against the Phase 1 acceptance criteria, then commit, push
   and run `scripts/repo-health-check.sh`.
