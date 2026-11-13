# ORBIT — web app

The research command center for ORBIT: start research, watch the bounded
research graph work live, inspect evidence, claims, conflicts, gaps and
provenance, and read a report in which every statement traces back to a source.

React 19 · TypeScript 5.9 (strict) · Vite 8 · Tailwind CSS 4 · Radix primitives ·
React Router 8 · TanStack Query 5 · React Hook Form + Zod 4 · Clerk · Vitest 5 · Playwright.
Toolchain rationale: [ADR 0009](../docs/decisions/0009-frontend-toolchain.md).
API contract: [docs/api-design.md](../docs/api-design.md); every field the app
consumes and every judgement call is listed in [API_ASSUMPTIONS.md](API_ASSUMPTIONS.md).

## Setup

Requirements: Node ≥ 24 (`.nvmrc` pins 26, the current LTS) and pnpm 10.

```bash
cd frontend
pnpm install --frozen-lockfile
cp .env.example .env.local      # then pick an auth mode
pnpm dev                        # http://localhost:5173
```

The app needs the ORBIT API (`VITE_API_BASE_URL`, default `http://localhost:8000`)
and the API's `CORS_ALLOWED_ORIGINS` must include the app origin. The app ships
no mock data: without an API, screens show their error states.

## Environment variables

All are `VITE_*`, compiled into the bundle and **public**. Only publishable values belong here.

| Variable | Required | Meaning |
|---|---|---|
| `VITE_AUTH_MODE` | yes | `clerk` or `dev`. Missing/other values show a configuration-error screen. |
| `VITE_CLERK_PUBLISHABLE_KEY` | with `clerk` | Clerk publishable key (`pk_…`). A missing key is an error — never a silent switch to dev mode. A secret key (`sk_…`) is rejected. |
| `VITE_API_BASE_URL` | no | API origin, default `http://localhost:8000`. |
| `VITE_DEV_USERS` | no | Dev mode identities for the switcher, default `dev-alice,dev-bob`. |
| `VITE_MAX_UPLOAD_MB` | no | Client-side upload size check, default `25`; keep equal to the API's `MAX_UPLOAD_MB`. |

Vite reads env files at startup; restart `pnpm dev` after editing them.

### Auth modes

- **`clerk`** — `ClerkProvider`, branded sign-in/sign-up pages (`/sign-in`, `/sign-up`),
  avatar menu with "Manage account" and sign-out, loading and signed-out states,
  protected routes. Every API call sends `Authorization: Bearer <getToken()>`;
  the token is fetched per request (Clerk refreshes it) and never stored, logged
  or put in a URL. Clerk is lazy-loaded, so dev builds never download it.
- **`dev`** — an explicit development identity. Requests send
  `X-Dev-User: <id>`; a "Development identity" badge is always visible. The
  account menu switches between identities; each identity gets a fresh query
  cache, so switching demonstrates workspace isolation (another user's task
  shows "not found"). The API honours the header only with
  `APP_ENV=development|test` and `DEV_AUTH_ENABLED=true`.

## Scripts

| Script | Does |
|---|---|
| `pnpm dev` | Vite dev server on port 5173 |
| `pnpm build` | Production build to `dist/` (adds a Content-Security-Policy meta tag) |
| `pnpm preview` | Serve the production build on port 4173 |
| `pnpm typecheck` | `tsc` for the app and the Node-side config/E2E projects |
| `pnpm lint` | ESLint (typescript-eslint `strictTypeChecked` + `stylisticTypeChecked`, React Hooks, zero warnings) |
| `pnpm test` | Vitest + React Testing Library (jsdom) |
| `pnpm e2e` | Playwright (Chromium) against a live stack, see below |

## Architecture

```text
src/
├── main.tsx                 reads config → config-error screen or router
├── config/env.ts            VITE_* parsing and validation (auth mode is explicit)
├── app/                     routes, providers (auth → API client → per-identity QueryClient), route guard
├── lib/
│   ├── api/
│   │   ├── client.ts        the single HTTP client: auth headers, X-Request-ID, AbortSignal, envelope → ApiError, Zod validation
│   │   ├── errors.ts        ApiError, error envelope schema, Retry-After
│   │   ├── schemas.ts       Zod schemas mirroring docs/api-design.md
│   │   ├── orbit.ts         typed endpoint functions
│   │   ├── keys.ts          query keys (everything task-scoped lives under ["research","task",id])
│   │   ├── queries.ts       TanStack Query hooks per resource
│   │   ├── sse.ts           incremental WHATWG SSE parser
│   │   ├── stream.ts        fetch-based SSE client: Last-Event-ID resume, backoff, idle watchdog, terminal events
│   │   ├── useResearchStream.ts  merges events into the Query cache and invalidates affected resources
│   │   └── events.ts        event log merging and display metadata
│   ├── auth/                auth context, Clerk bridge (lazy), dev identity provider
│   ├── modes.ts, labels.ts  documented mode budgets; labels for statuses, stop reasons, verification…
│   └── forms/research.ts    New Research Zod schema
├── components/
│   ├── ui/                  shadcn-style primitives on Radix (button, badge, card, dialog/sheet, menu, tooltip, form)
│   ├── charts/              small hand-built SVG/HTML charts (columns, segmented bars, meters, rings, bar lists)
│   ├── layout/              app shell, collapsible sidebar, mobile drawer, identity controls
│   ├── research/            report viewer, sanitized Markdown, evidence drawer, timeline, provenance explorer, panels
│   └── states/              loading, empty, error (with request id), notices
└── pages/                   Dashboard, New Research, Workspace tabs, History, Sources, Analytics, Trust & Quality, Settings
```

**Data flow.** Views call hooks in `queries.ts`; query functions forward
TanStack Query's `AbortSignal` to `fetch`, so unmounting a view cancels its
requests. The research workspace is remounted per task id (`key={taskId}`) and
task data never uses placeholder data, so switching tasks can neither show the
previous task's data nor keep its requests or event stream alive (covered by tests).

**Live updates.** `EventSource` cannot send auth headers, so `stream.ts` reads
the response body itself. It resumes with `Last-Event-ID` (cached per task, so
remounting resumes instead of replaying), honours the server's `retry:` hint,
backs off exponentially with jitter (3 s → 30 s, `Retry-After` respected),
ignores heartbeats, reconnects when nothing arrives for 45 s, stops on
`task.completed` / `task.failed` / `task.cancelled`, and gives up after 8
consecutive failed reconnects, offering a manual "Reconnect". Events are merged into
`["research","task",id,"events"]`; affected resources are invalidated in
batches. A 15-second poll of active tasks is only a safety net.

**Screens.** Dashboard · New Research (validated objective, mode cards with the
documented budgets, source switches, optional document pinning, idempotent
submit) · Research Workspace (header with live status, counts and cancel; tabs
for Overview, Timeline, Plan, Evidence, Claims, Claim detail, Conflicts, Gaps,
Intelligence, Provenance, Report) · History (search, status/mode/date filters in
the URL, cursor pagination) · Sources (upload with client-side checks,
ingestion status polling, delete) · Analytics (real metrics only, low-sample and
empty states) · Trust & Quality (pipeline, grounding, citations, verification,
guardrails, evaluation results) · Settings (profile, workspace, auth state,
research configuration, health/readiness). Deterministic output carries a
visible "Deterministic" badge and banner everywhere it appears.

**Design system.** Tokens live in `src/styles/globals.css` (OKLCH neutrals,
indigo primary, teal "signal" accent, status colours with AA-contrast `-ink`
variants, CVD-validated chart series). Light, dark and system themes;
`prefers-reduced-motion` disables animation; focus rings on every interactive
element; Geist and Geist Mono are self-hosted (no third-party font requests).

## Security notes

- Markdown is rendered with `react-markdown` + `rehype-sanitize`; raw HTML is
  skipped, unsafe URL schemes removed, images not loaded, and external links
  open with `rel="noopener noreferrer"`. No `dangerouslySetInnerHTML`.
- Production builds include a CSP meta tag (`default-src 'self'`; `connect-src`
  limited to the API origin and, in Clerk mode, the Clerk Frontend API decoded
  from the publishable key). Hosting should also send the policy as a header
  with `frame-ancestors`.
- `localStorage` holds only UI preferences (theme, sidebar). The dev identity is
  kept in memory. `fetch` uses `credentials: "omit"`.
- ESLint forbids `any`, type assertions, `@ts-ignore` and `console`.

## Testing

`pnpm test` runs unit and integration tests with request mocking confined to
tests (`src/test/fetch.ts` stubs `fetch`; the app itself has no mock data):

- API client: envelope parsing, Retry-After, network/abort handling, schema mismatches, header injection.
- SSE: parser edge cases (CRLF split across chunks, BOM, comments, NULL ids), resume with
  `Last-Event-ID`, duplicate skipping, terminal events, heartbeats, fatal vs transient errors, abort.
- Task switching: the previous task's request and stream are aborted; a late response never renders.
- New Research: length/source validation, server 422 mapping, rate-limit notice, Idempotency-Key reuse.
- Report: citation → evidence/source drawer, numeric labels, 409 "not ready" state, Markdown export.
- Markdown sanitization: scripts, event handlers, `javascript:` URLs, raw HTML and images stripped.
- Auth states: configuration-error screen (no dev fallback), dev badge and header, identity switch, protected-route redirect.
- Mobile navigation drawer: open, navigate, close, focus return.

### End-to-end (Playwright)

Specs in `e2e/` run against a **live stack in dev auth mode** and are skipped
unless `E2E_BASE_URL` is set: create research → live timeline → report →
Markdown/JSON export; document upload and ingestion; history search and reopen.

```bash
pnpm exec playwright install chromium     # once; browsers are not bundled
E2E_BASE_URL=http://localhost:5173 pnpm e2e
```

## Not done yet

- Playwright E2E specs are written but have not been run yet; running them in CI against the real stack is Phase 12 work. The app was exercised manually against the live backend (dev identity, deterministic mode).
- Visual regression tests and an automated accessibility audit (e.g. axe) are not set up.
