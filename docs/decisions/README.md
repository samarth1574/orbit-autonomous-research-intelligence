# Architecture Decision Records

Each record captures one significant decision: the context, what was decided,
the consequences, and the alternatives that were rejected. Records are never
rewritten after acceptance; a changed decision gets a new record that
supersedes the old one.

## Status values

| Status | Meaning |
|---|---|
| Proposed | Under discussion; not yet binding |
| Accepted | Binding for implementation |
| Superseded by NNNN | Replaced by a later record; kept for history |
| Deprecated | No longer applies; no replacement |

## Index

| ADR | Title | Status |
|---|---|---|
| [0001](0001-monorepo-and-tooling.md) | Monorepo with uv (backend) and pnpm (frontend) | Accepted |
| [0002](0002-postgres-job-queue.md) | Durable execution through a PostgreSQL job queue | Accepted |
| [0003](0003-clerk-authentication.md) | Clerk sessions with backend JWT verification | Accepted |
| [0004](0004-model-provider-abstraction.md) | Model provider abstraction with a deterministic provider | Accepted |
| [0005](0005-workspace-isolation.md) | Workspace isolation in the data-access layer | Accepted |
| [0006](0006-embeddings-in-pgvector.md) | Embeddings in pgvector with one configured dimension | Accepted |
| [0007](0007-pdf-parsing-library.md) | pypdf for PDF text extraction | Accepted |
| [0008](0008-sse-over-persisted-events.md) | SSE served from persisted research events | Accepted |
| [0009](0009-frontend-toolchain.md) | Frontend toolchain: TypeScript 5.9, Vite 8, Vitest 5, 7-day release cooldown | Accepted |
| [0010](0010-ocr-tesseract.md) | Tesseract OCR (subprocess, measured settings) for scanned uploads; pypdfium2 rendering | Accepted |

## Template

```markdown
# NNNN — Title

- **Status:** Proposed | Accepted | Superseded by NNNN | Deprecated
- **Date:** YYYY-MM-DD

## Context

What problem forces a decision, and which constraints apply.

## Decision

What we will do, stated precisely enough to implement and test.

## Consequences

Positive and negative effects, including new obligations.

## Alternatives considered

Each option and why it was rejected.
```

New records take the next free number and are added to this index and to the
decision index in [`../architecture.md`](../architecture.md).
