# Contributing to ORBIT

ORBIT is built in phases (see [`IMPLEMENTATION_PLAN.md`](IMPLEMENTATION_PLAN.md)).
These rules keep the local clone and GitHub in sync and the codebase honest.

## Starting a work session

The repository, not chat history, is the record of the project. Before changing
anything:

1. Read [`PROJECT_STATUS.md`](PROJECT_STATUS.md).
2. Read [`IMPLEMENTATION_PLAN.md`](IMPLEMENTATION_PLAN.md).
3. Run `git status` and `git log --oneline -10`.
4. Inspect the actual files involved.
5. Resume from the last verified checkpoint in `PROJECT_STATUS.md`.

## Branches and commits

- `main` is the integration branch and always matches the last verified
  checkpoint. Larger or risky changes may use a short-lived branch and a pull
  request.
- Use [Conventional Commits](https://www.conventionalcommits.org/):
  `feat(rag): ...`, `fix(auth): ...`, `docs: ...`, `test: ...`, `chore: ...`.
- Commits are authored and committed as the repository owner (`samarth1574`).
  Do not add `Co-Authored-By` trailers or tool-attribution lines to commit
  messages or pull request descriptions.
- Commit at every meaningful milestone. Never leave a large set of changes
  uncommitted across phases.
- Stage explicit paths. Do not run `git add .` without first reviewing
  `git status --short` and the ignored files (`git status --ignored`).

## Before every push

```bash
git status --short
git diff --check
git diff --cached
scripts/scan-secrets.sh
```

After pushing, confirm the remote has the commit (for example
`git fetch origin && git status -sb`). Work is not backed up until the push is
verified.

## Secrets and security

- Real configuration lives only in `.env`, which is git-ignored. Document new
  variables in `.env.example` with empty values or the `CHANGE_ME` placeholder.
- Variables prefixed `VITE_` are bundled into browser code and are public.
  Never put secrets in them.
- Never paste credentials into issues, pull requests, chat or logs.
- `scripts/scan-secrets.sh` is a best-effort pattern scan. It does not replace
  care: if a secret is ever committed, rotate it, even after removing it from
  history.
- Retrieved research content is untrusted data. Never let it reach a code path
  that executes commands, reads files or changes tool permissions.

## Code standards

**TypeScript (frontend)**

- `strict` mode. No `any`, no `@ts-ignore`, and no type assertions used to
  silence real type errors.
- One centralized API client; server state through TanStack Query.
- Never render untrusted HTML without sanitization.

**Python (backend)**

- Type hints throughout; the type checker and linter run in CI.
- Pydantic schemas at every API boundary.
- Every query on private data is scoped by the authenticated user's workspace,
  never by an ID supplied by the browser.

**General**

- Prefer clear, explicit code over clever abstractions.
- Record significant architecture decisions as ADRs in `docs/decisions/`.
- Record known gaps in `docs/known-limitations.md` rather than hiding them.

## Tests

- New behaviour ships with tests. Unit tests must not require Docker or network
  access.
- Tests that need live model providers must report SKIPPED when credentials are
  absent, never PASS.
- Never describe a feature as working because its files exist; run it.

## Definition of done for a change

- Tests and checks for the touched area pass locally.
- Documentation and `.env.example` are updated where relevant.
- `PROJECT_STATUS.md` reflects the new state.
- The commit is pushed and visible on GitHub.
