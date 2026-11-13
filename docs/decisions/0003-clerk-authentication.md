# 0003 — Clerk sessions with backend JWT verification

- **Status:** Accepted
- **Date:** 2026-11-13

## Context

ORBIT needs sign-in, sign-up, session management and protected routes in the
browser, and every private API call must be authorized from a verified
identity — never from a `user_id` or `workspace_id` the browser sends. The
brief prefers Clerk, requires a development identity for deterministic tests,
and requires production to refuse to start without authentication
configuration.

## Decision

- **Frontend:** `ClerkProvider`, Clerk sign-in/sign-up, user menu and
  sign-out; protected routes; the session token is attached to API requests
  as `Authorization: Bearer <token>`. Only the publishable key
  (`VITE_CLERK_PUBLISHABLE_KEY`) reaches the browser.
- **Backend verification** of every bearer token:
  - signature against Clerk's JWKS (`CLERK_JWKS_URL`), with key caching and
    refresh on unknown `kid`; only asymmetric algorithms accepted;
  - `exp` and `nbf` with a small clock-skew allowance;
  - `iss` equals `CLERK_ISSUER`;
  - `azp` is in `CLERK_AUTHORIZED_PARTIES`;
  - `sub` present and non-empty.
  Any failure returns `401 unauthenticated` with no detail about which check
  failed.
- **Identity mapping:** `sub` maps to an internal `users` row (unique on
  provider + external subject). The first authenticated request creates the
  user and a personal workspace **idempotently** (unique constraints plus
  upsert), so concurrent first requests create exactly one of each.
- **Authorization** derives a `WorkspaceScope` from the internal user and
  membership — see [0005](0005-workspace-isolation.md).
- **Development identity:** the `X-Dev-User` header is accepted only when
  `APP_ENV` is `development` or `test` **and** `DEV_AUTH_ENABLED=true`;
  otherwise it is ignored. It is never inferred from missing Clerk or model
  keys.
- **Startup checks:** with `APP_ENV=production`, the API refuses to start if
  `CLERK_ISSUER`, `CLERK_JWKS_URL` or `CLERK_AUTHORIZED_PARTIES` is missing,
  if `DEV_AUTH_ENABLED` is true, if a `CHANGE_ME` placeholder secret is
  present, or if CORS allows `*` (full list in the
  [security model](../security-model.md)).
- Tokens and `Authorization` headers are never logged (see the redaction
  rules in the security model).

## Consequences

Positive:

- Hosted, well-maintained identity UI and session handling; no password
  storage in ORBIT.
- The backend trusts only cryptographically verified claims; the dev identity
  cannot leak into production through misconfiguration.

Negative:

- A runtime dependency on Clerk's availability for sign-in and JWKS fetches
  (mitigated by JWKS caching).
- Local end-to-end auth needs a Clerk development instance; automated tests
  use the gated dev identity or locally signed test tokens instead.
- Vendor coupling in the frontend; the backend side is plain JWT/JWKS and
  portable.

## Alternatives considered

- **Auth0:** comparable capabilities; more configuration overhead for this
  scope, and the brief prefers Clerk.
- **Supabase Auth:** attractive with Supabase Postgres, but couples identity
  to a hosting choice ORBIT has not made.
- **Self-hosted sessions/passwords:** full control, but ORBIT would then own
  password storage, reset flows and MFA — more risk with no product benefit.
