# 0001 — Monorepo with uv (backend) and pnpm (frontend)

- **Status:** Accepted
- **Date:** 2026-11-13

## Context

ORBIT has a Python backend (API and worker), a React frontend, evaluation
datasets, infrastructure files and documentation. The brief asks for a clear
monorepo, separately managed backend and frontend dependencies, and lockfiles.
The API contract, research engine and UI change together, so atomic commits
across them matter more than independent release cadences.

## Decision

- One repository with top-level `backend/`, `frontend/`, `evals/`, `infra/`,
  `docs/`, `scripts/`, `release/` and `.github/workflows/`.
- **Backend:** managed with [uv](https://docs.astral.sh/uv/) —
  `backend/pyproject.toml` declares dependencies and tool configuration;
  `backend/uv.lock` is committed. Python `>= 3.12`. CI installs with
  `uv sync --frozen` so the lockfile is the single source of resolved versions.
- **Frontend:** managed with pnpm — `frontend/package.json` and
  `frontend/pnpm-lock.yaml` committed; Node.js LTS pinned with
  `frontend/.nvmrc` and `engines`. CI installs with
  `pnpm install --frozen-lockfile`.
- The two dependency trees never share a manifest; each has its own CI job.
- Exact versions are recorded in [`../dependency-baseline.md`](../dependency-baseline.md)
  and upgraded deliberately, not opportunistically.

## Consequences

Positive:

- One commit can change an API schema, its consumer and its tests.
- uv resolves and installs quickly and produces a cross-platform lockfile;
  frozen installs make CI reproducible.
- pnpm's content-addressed store keeps `node_modules` small, which matters on
  a disk-constrained development machine.

Negative:

- Contributors need uv and pnpm installed in addition to Python and Node.
- CI must path-filter jobs so a docs change does not run every pipeline.
- A monorepo makes it easy to couple modules accidentally; the dependency rule
  in `architecture.md` §4 has to be enforced in review.

## Alternatives considered

- **pip + pip-tools:** workable lockfiles, but slower and with two tools to
  coordinate (`pip-compile`, `pip-sync`). Rejected in favour of a single tool.
- **Poetry:** mature, but slower resolution and its own non-standard
  metadata history; uv covers the same needs with standard `pyproject.toml`.
- **npm or Yarn:** npm duplicates more on disk; Yarn Berry's Plug'n'Play adds
  tooling friction. pnpm is fast, strict about undeclared dependencies and
  disk-efficient.
- **Polyrepo (separate backend and frontend repositories):** independent
  release cycles are not needed, and cross-repo contract changes would require
  coordinated pull requests. Rejected.
