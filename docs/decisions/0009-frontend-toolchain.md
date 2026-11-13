# 0009 — Frontend toolchain: TypeScript 5.9 with Vite 8, Vitest 5 and a release cooldown

- **Status:** Accepted
- **Date:** 2026-11-13

## Context

The brief requires strict TypeScript and type-aware linting (typescript-eslint
`strictTypeChecked`). The [dependency baseline](../dependency-baseline.md) lists
TypeScript 7.0.2 as latest and asks Phase 9 to adopt it only if Vite, Vitest and
typescript-eslint all work with it, otherwise to use the latest 5.x. Checked on
2026-11-13 with `npm view` and real runs:

- `typescript@7.0.2` exports only `lib/version.cjs` plus `unstable/*` entry points;
  the classic compiler API that type-aware lint rules use is gone.
- `typescript-eslint@8.72.1` (and 8.72.2) declares `typescript >=4.8.4 <6.1.0`.
- In a scratch project, TS 7 `tsc` typechecked `frontend/` with zero errors
  (~0.4 s vs ~2.8 s for 5.9), but typescript-eslint aborted: "typescript-eslint
  does not support TS 7.0".
- Vite 8 (Rolldown/Oxc) and Vitest 5 transpile without `tsc`; they work either way.

## Decision

- **TypeScript 5.9.3** (latest 5.x) for both `pnpm typecheck` and typescript-eslint.
- Vite 8.3.6, Vitest 5.1.0 (jsdom 31), React 19.3.1, React Router 8.5.1,
  TanStack Query 5.106.1, Tailwind CSS 4.3.4, Zod 4.6.7, `@clerk/react` 6.18.6,
  ESLint 10.14.0 + typescript-eslint 8.72.1, Playwright 1.65.0 (no browsers bundled).
- **Supply-chain cooldown:** `frontend/pnpm-workspace.yaml` sets
  `minimumReleaseAge: 10080` (7 days) for direct and transitive dependencies,
  mirroring the backend's `exclude-newer`. Direct versions are exact pins; the
  lockfile is the source of truth. Releases from 2026-11-06 onwards were skipped
  (e.g. Vite 8.3.8, Tailwind 4.3.5, Clerk 6.18.7). No dependency may run install scripts.
- Node: `"engines": {"node": ">=24"}`, `.nvmrc` = 26 (current LTS).

## Consequences

- Type-aware lint rules (no floating promises, no unsafe `any`, no type
  assertions) run against the same compiler as `pnpm typecheck`.
- Typecheck is slower than TS 7 would be; acceptable at this codebase size.
- Revisit when typescript-eslint supports TS ≥ 7.1 (typescript-eslint issue 10940):
  bump `typescript`, re-run the full gate and record it in a new ADR.

## Alternatives considered

- **TS 7 for `tsc`, TS 5/6 for lint side by side:** two compilers can disagree;
  rejected for a single source of truth.
- **TypeScript 6.0.3:** inside typescript-eslint's range, but a transition release
  with deprecations; the baseline names 5.x as the fallback. Not adopted now.
- **Drop type-aware linting:** violates the brief's frontend engineering rules.
