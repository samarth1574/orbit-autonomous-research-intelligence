# 0005 — Workspace isolation in the data-access layer

- **Status:** Accepted
- **Date:** 2026-11-13

## Context

All private data — tasks, reports, evidence, claims, provenance, sources,
documents, chunks, analytics, exports and evaluation results — belongs to a
workspace. The brief requires every private query to enforce workspace
ownership, forbids trusting browser-supplied IDs, requires vector queries to
be workspace-scoped so an omitted filter cannot leak data, and requires
consistent responses for unknown and foreign resources.

## Decision

- Every private table has `workspace_id NOT NULL` referencing `workspaces`.
- **`WorkspaceScope(workspace_id, user_id)`** is built only from the
  authenticated principal and its membership. Repository/query functions for
  private data take a scope as a required argument; there is no unscoped
  variant for private tables.
- **Composite foreign keys:** child tables reference parents on
  `(workspace_id, id)` (parents carry a matching unique constraint), so the
  database itself rejects a link across workspaces — for example a claim
  linked to evidence from another workspace.
- **Retrieval SQL** (pgvector similarity and PostgreSQL full-text search)
  always includes `workspace_id = :workspace_id` in the statement itself, not
  as an optional post-filter. The retrieval function signature requires the
  scope.
- **Responses:** a resource that does not exist and a resource in another
  workspace both return `404 not_found` with an identical body and similar
  timing.
- **Tests:** every private endpoint gets IDOR tests with two users/workspaces;
  retrieval tests seed both workspaces and assert zero cross-workspace hits.

## Consequences

Positive:

- Isolation does not depend on UI behaviour or on remembering a filter in
  each query.
- Composite FKs make cross-workspace references impossible at the storage
  level, not just unlikely.
- Uniform 404s avoid leaking which IDs exist.

Negative:

- Composite keys add columns to indexes and foreign keys, and make ORM
  relationships more verbose.
- Code outside the repository layer (raw SQL in a migration or script) can
  still bypass scoping; review and tests must cover it.

## Alternatives considered

- **PostgreSQL Row-Level Security as the only control:** strong, but requires
  setting a per-transaction session variable correctly on every pooled
  connection, and failures are hard to diagnose. **Deferred** as
  defense-in-depth hardening on top of application scoping (candidate for
  Phase 12), not rejected.
- **Schema-per-tenant or database-per-tenant:** strong isolation, but
  migrations and cross-workspace analytics become operationally heavy for a
  product with personal workspaces.
- **Filtering only in services or routers:** a single forgotten filter leaks
  data. Rejected.
