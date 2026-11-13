# ORBIT — API Design

_Phase 1 design · 2026-11-13 · nothing here is implemented yet except where
a later phase marks it done._ REST + Server-Sent Events served by FastAPI.
Pydantic models in `backend/app/schemas/` are the contract; FastAPI generates
the OpenAPI document from them. Data model: [database design](database-design.md).

## 1. Conventions

| Concern | Rule |
|---|---|
| Base path | `/api`; a breaking change introduces `/api/v2` |
| Format | JSON (`application/json`, UTF-8); exports as noted |
| Auth | `Authorization: Bearer <Clerk session JWT>` on every endpoint except health/ready |
| Dev identity | `X-Dev-User: <name>` honoured **only** when `APP_ENV` is `development` or `test` **and** `DEV_AUTH_ENABLED=true`; otherwise ignored (request is then unauthenticated). See [security model](security-model.md) |
| Authorization | The workspace is derived from the verified identity. Request bodies and paths never carry `user_id` or `workspace_id` |
| Foreign resources | Unknown and other-workspace IDs both return `404 not_found` with an identical body |
| IDs / time | UUID strings; ISO-8601 UTC timestamps |
| Request IDs | `X-Request-ID` accepted if it matches `^[A-Za-z0-9-]{8,64}$`, else generated; always echoed in the response header and `error.request_id` |
| Body limits | JSON bodies ≤ 64 KB; uploads ≤ `MAX_UPLOAD_MB` |
| CORS | Origins from `CORS_ALLOWED_ORIGINS` only; credentials not required (bearer tokens) |
| OpenAPI | `/api/openapi.json` and `/api/docs` are served only when `APP_ENV` is `development` or `test` |

### Pagination

Cursor-based for every list endpoint: `?limit=` (default 20, max 100) and
`?cursor=` (opaque, from the previous response). Sort is `created_at DESC,
id DESC`.

```json
{ "items": [ ... ], "next_cursor": "eyJjIjoi..." }
```

`next_cursor` is `null` on the last page. An invalid cursor is `400 bad_request`.

### Error envelope

```json
{
  "error": {
    "code": "validation_error",
    "message": "Request validation failed.",
    "request_id": "6f1c2a9e-...",
    "details": [ { "field": "objective", "issue": "too_short" } ]
  }
}
```

`details` is optional. Validation details name the field and the issue but
never echo submitted values. Non-field reasons use `{"issue": "<reason>"}`.
`message` is safe for display and never contains stack traces, SQL, file
paths, URLs with credentials or provider error bodies.

| Code | HTTP | When |
|---|---|---|
| `bad_request` | 400 | Malformed request, invalid cursor, unsupported query parameter value |
| `unauthenticated` | 401 | Missing, invalid, expired or wrong-issuer/party token |
| `not_found` | 404 | Unknown route or resource, **including resources in another workspace** |
| `conflict` | 409 | State conflict (`issue`: `report_not_ready`, `task_not_cancellable`, `duplicate_document`) |
| `payload_too_large` | 413 | Upload or body over the limit |
| `unsupported_media_type` | 415 | Upload content is not an allowed type (detected from bytes, not the extension) |
| `validation_error` | 422 | Schema or semantic validation failure |
| `rate_limited` | 429 | Limit exceeded; `Retry-After` header set (`issue`: `request_rate`, `task_rate`, `concurrent_task_limit`, `upload_rate`) |
| `internal_error` | 500 | Unexpected failure; details only in server logs, correlated by `request_id` |
| `service_unavailable` | 503 | Dependency unavailable (database, required provider) |

`403` is intentionally unused for resource access: the API never confirms
that a foreign resource exists.

### Rate limits

| Scope | Limit | Enforcement |
|---|---|---|
| All authenticated requests | 300 / minute / user | In-process token bucket per API instance (best-effort; documented limitation) |
| `POST /api/research` | 20 / hour / workspace | Counted in PostgreSQL over `research_tasks.created_at` |
| Concurrent running tasks | 3 / workspace (`queued` + `running` + `cancelling`) | PostgreSQL count inside the create transaction |
| `POST /api/documents` | 30 / hour / workspace | PostgreSQL count over `documents.created_at` |

## 2. Shared schemas

**TaskSummary**

| Field | Type |
|---|---|
| id | uuid |
| title | string \| null |
| objective | string |
| mode | `quick` \| `standard` \| `deep` |
| status | `queued` \| `running` \| `cancelling` \| `cancelled` \| `completed` \| `failed` |
| generation_mode | `live` \| `deterministic` |
| stop_reason | string \| null |
| counts | `{sources, evidence, claims, verified_claims, conflicts}` integers |
| created_at, started_at, completed_at | timestamp \| null |

**EvidenceItem**: `id`, `evidence_type`, `content`, `locator`, `retrieved_at`,
`step_id`, `source` (`{id, kind, title, url, publisher, published_at,
availability}`).

**Document**: `id`, `title`, `original_filename`, `media_type`, `size_bytes`,
`status` (`pending` \| `processing` \| `ready` \| `failed`), `error_code`,
`page_count`, `chunk_count`, `source_id`, `created_at`, `updated_at`.

## 3. Identity and health

| Method & path | Auth | Response |
|---|---|---|
| `GET /api/health` | None | `200 {"status": "ok", "service": "orbit-api", "version": "<semver>"}` — liveness only |
| `GET /api/ready` | None | `200 {"status": "ready", "checks": {"database": "ok"}}` or `503 {"status": "not_ready", "checks": {"database": "unavailable"}}`; never includes hosts, URLs or exception text |
| `GET /api/auth/me` | Bearer | `200 {user: {id, display_name, email, avatar_url}, workspace: {id, name, role}, auth: {provider: "clerk" \| "dev"}}`; provisions the user and personal workspace idempotently on first call; `401` |

## 4. Research

All research endpoints require a bearer token and resolve `task_id` within
the caller's workspace (`404` otherwise).

| Method & path | Purpose | Success |
|---|---|---|
| `POST /api/research` | Create and enqueue a task | `202` |
| `GET /api/research` | History | `200` page of TaskSummary |
| `GET /api/research/{task_id}` | Task detail | `200` |
| `GET /api/research/{task_id}/stream` | SSE progress | `200 text/event-stream` |
| `GET /api/research/{task_id}/report` | Latest report version | `200` |
| `POST /api/research/{task_id}/cancel` | Request cancellation | `202` |
| `GET /api/research/{task_id}/quality` | Research quality summary | `200` |
| `GET /api/research/{task_id}/provenance` | Provenance graph | `200` |
| `GET /api/research/{task_id}/claims/{claim_id}` | Claim detail | `200` |
| `GET /api/research/{task_id}/evidence` | Evidence list (addition) | `200` page |
| `GET /api/research/{task_id}/claims` | Claim list (addition) | `200` page |
| `GET /api/research/{task_id}/conflicts` | Conflict list (addition) | `200` |
| `GET /api/research/{task_id}/export/markdown` | Report export | `200 text/markdown` |
| `GET /api/research/{task_id}/export/json` | Full artifact export | `200 application/json` |

### POST /api/research

Headers: optional `Idempotency-Key` (1–64 chars). Repeating a key within the
workspace returns the original task with `202` instead of creating another.

| Field | Type | Rules |
|---|---|---|
| objective | string | Trimmed; 10–4000 chars |
| mode | enum | `quick` \| `standard` \| `deep`; default `standard` |
| sources | object | `{web: bool, academic: bool, documents: bool}`; default all true; at least one true |
| document_ids | uuid[] | Optional, ≤ 50; each must be a `ready` document in the workspace, else `422` with `{"field": "document_ids", "issue": "unknown_document"}` (same for unknown and foreign) |

Response `202`: `{task: TaskSummary, links: {self, stream, report}}`.
Errors: `401`, `422`, `429` (`task_rate`, `concurrent_task_limit`).
Budgets come from the server-side mode table; the request cannot raise them.

### GET /api/research

Query: `status`, `mode` (repeatable), `q` (full-text over objective, ≤ 200
chars), `created_after`, `created_before`, `limit`, `cursor`.

### GET /api/research/{task_id}

TaskSummary plus: `budgets` (limits snapshot), `budget_usage`, `options`,
`plan` (`{version, title, sub_questions[], completion_criteria[]}`),
`steps[]` (`{id, plan_version, ordinal, kind, question, tool, status,
started_at, completed_at}`), `gaps[]` (`{id, description, priority, status,
followup_step_id}`), `last_event_seq`, `error` (`{code, message}` or null).

### GET /api/research/{task_id}/report

`200`: `{id, version, title, sections[] ({key, heading, markdown,
citation_labels[]}), citations[] ({label, evidence_id, claim_id, section_key,
validation_status, source: {id, kind, title, url, availability}}),
citation_validated, guardrails ({passed, checks[{name, status, detail}]}),
reproducibility, generation_mode, word_count, created_at}`.
`409 conflict` (`report_not_ready`) while the task has no report.

### POST /api/research/{task_id}/cancel

| Current status | Effect | Response |
|---|---|---|
| `queued` | Task → `cancelled`, job → `cancelled`, event `task.cancelled`, one transaction | `202` |
| `running` | Row locked and re-read; `cancel_requested_at` set, status → `cancelling`, event `task.cancel_requested`; the worker stops at the next node boundary or before its next tool call / claim verification, persists partial state and emits `task.cancelled` | `202` |
| `cancelling` | No-op (idempotent) | `202` |
| `completed`, `failed`, `cancelled` | None | `409 conflict` (`task_not_cancellable`) |

Cancellation is cooperative: an in-flight tool call finishes or hits its
timeout first. Cancelled tasks keep their evidence and events; no report is
generated, and `stop_reason = cancelled`.

### GET /api/research/{task_id}/quality

`{final: bool, coverage: {sub_questions_total, answered, partial,
unanswered, ratio}, source_diversity: {...}, source_quality: {...},
verification: {<status>: count}, conflicts: {by_type, by_resolution},
confidence: {overall, components}, stopping: {reason, budget_usage, limits},
generation_mode}`. `final = false` while the task is running (partial values
from persisted state). Component definitions live in
[research-engine.md](research-engine.md).

### GET /api/research/{task_id}/provenance

Query: optional `focus` (`<kind>:<ref_id>`, e.g. `claim:…`) and `depth`
(1–6, default 3). Response `{nodes[] ({id, kind, ref_id, ref_key, label,
attributes}), edges[] ({id, from, to, kind}), truncated: bool}`; at most 500
nodes per response.

### GET /api/research/{task_id}/claims/{claim_id}

`{id, text, claim_type, importance, verification_status, confidence,
evidence[] ({relation, strength, rationale, evidence: EvidenceItem}),
verifications[] ({status, method, generation_mode, rationale, created_at}),
conflicts[] ({id, conflict_type, resolution, summary}), citation_labels[],
provenance_path[] (node ids from objective to claim)}`. The claim must belong
to `task_id` in the caller's workspace.

### Exports

| Endpoint | Body | Headers |
|---|---|---|
| `/export/markdown` | Persisted `research_reports.markdown` (latest version) with citations appended | `Content-Disposition: attachment; filename="orbit-report-<task_id>.md"` |
| `/export/json` | `{schema_version, task, plan, steps, report, citations, claims, verifications, conflicts, evidence, sources, provenance, quality, reproducibility, generation_mode}` | `Content-Disposition: attachment; filename="orbit-report-<task_id>.json"` |

Both return `409 conflict` (`report_not_ready`) without a report, and both
are built from persisted rows, never reconstructed in the browser.

## 5. Documents

| Method & path | Request | Success | Errors |
|---|---|---|---|
| `POST /api/documents` | `multipart/form-data`: `file` (required), `title` (optional, ≤ 300 chars) | `202 {document: Document}` (status `pending`, ingestion job enqueued) | `413`, `415`, `409` (`duplicate_document`, `details` include `existing_document_id`), `422`, `429` (`upload_rate`) |
| `GET /api/documents` | `status`, `q` (title), `limit`, `cursor` | `200` page of Document | `400` |
| `GET /api/documents/{document_id}` | — | `200 Document` | `404` |
| `DELETE /api/documents/{document_id}` | — | `204` | `404` |

Allowed types (detected from content): PDF, plain text, Markdown, DOCX.

**Added in Phase 8:** `GET /api/research/modes` (the server-side budgets per mode, so the
UI never shows hard-coded limits) and `GET /api/research/{task_id}/evidence/{evidence_id}`
(one evidence item with its source, for the citation drawer). Both are workspace-scoped.

**Knowledge-base retrieval (addition, Phase 4):** `POST /api/retrieval/search`
with `{query (1–1000 chars), k (1–50, default 8), strategy (semantic |
keyword | hybrid | reranked, default hybrid), document_ids? (≤ 50)}` returns
`{strategy, embedding_model, reranker, hits[] ({rank, chunk_id, document_id,
source_id, document_title, text, page_start, page_end, section_path, scores:
{dense, keyword, fused, rerank}})}` over the caller's `ready` documents only.
It exposes the same retriever the research engine uses, so retrieval can be
inspected directly.
Delete semantics are defined in
[database design §9](database-design.md#9-deletion-semantics).

## 6. Analytics and evaluation (additions)

| Method & path | Response |
|---|---|
| `GET /api/analytics/overview?window=7d\|30d\|90d` | `{window, totals: {tasks_created, tasks_completed, sources_collected, claims_verified, conflicts_detected}, activity[] ({date, tasks_created, tasks_completed}), by_mode, sample_size, low_sample: bool}` — computed from the caller's workspace rows only; never synthesized |
| `GET /api/evaluations/summary` | `{suites[] ({suite, latest: {status, generation_mode, metrics, thresholds, dataset_version, code_version, completed_at}}), live: {status: "passed" \| "failed" \| "skipped" \| "blocked", reason}}` — system runs plus the caller's workspace runs; a missing live provider reports `skipped`/`blocked`, never `passed` |

### Additions beyond brief Part 13

`/evidence`, `/claims` (list), `/conflicts`, `/api/analytics/overview` are
added because the Evidence Explorer, Claims, Conflict Intelligence and
Dashboard screens need them and their metrics must come from the backend.

## 7. Server-Sent Events

`GET /api/research/{task_id}/stream` · `Accept: text/event-stream`

- **Auth:** bearer header. The browser `EventSource` API cannot send headers,
  so the frontend uses a fetch-based SSE client. Tokens are never placed in
  query strings (they would end up in logs and history).
- **Resume:** `Last-Event-ID` header (or `?after=<seq>` for clients that
  cannot set it; the header wins). The server replays persisted events with
  `seq > Last-Event-ID` in order, then streams new ones. Reconnecting never
  re-executes work: the stream only reads `research_events`. A non-numeric
  `Last-Event-ID` is ignored (replay from `?after=` or the start).
- **Concurrency:** at most 5 open streams per user per API instance; the next
  one gets `429 rate_limited` (`too_many_streams`, `Retry-After: 5`).
- **Wake-up:** `LISTEN research_events` notifies the endpoint; the database
  remains the source of truth (a missed notification only delays delivery
  until the next poll, at most 2 s).
- **Heartbeat:** `event: heartbeat` every 15 s, sent **without** an `id:` line
  so it never advances the client's last event ID.
- **Termination:** after `task.completed`, `task.failed` or `task.cancelled`
  the server closes the stream. Connecting to a finished task replays the
  remaining events and closes.
- **Retry hint:** the first message sets `retry: 3000`.

Wire format:

```text
id: 42
event: evidence.added
data: {"seq":42,"task_id":"…","type":"evidence.added","created_at":"2026-11-13T19:40:00Z","payload":{"evidence_id":"…","source_id":"…","step_id":"…","evidence_type":"excerpt"}}
```

| Event | Payload (IDs, counts and safe text only) |
|---|---|
| `task.created` | `mode`, `generation_mode`, `budgets` |
| `task.started` | `worker_attempt` |
| `plan.created` | `plan_version`, `title`, `sub_question_count`, `step_count` |
| `plan.revised` | `plan_version`, `reason`, `added_steps`, `removed_steps` |
| `step.started` / `step.completed` | `step_id`, `kind`, `tool`, `status`, `result_count` |
| `tool.called` | `step_id`, `tool`, `status` (`ok` \| `error` \| `timeout` \| `blocked`), `duration_ms`, `result_count` |
| `evidence.added` | `evidence_id`, `source_id`, `step_id`, `evidence_type` |
| `claim.extracted` | `claim_id`, `importance`, `claim_type` |
| `gap.identified` | `gap_id`, `priority`, `description` |
| `followup.started` | `step_id`, `gap_id`, `followup_index` |
| `conflict.detected` | `conflict_id`, `conflict_type`, `claim_ids` |
| `claim.verified` | `claim_id`, `status`, `method` |
| `report.generated` | `report_id`, `version`, `citation_validated`, `word_count` |
| `guardrail.failed` | `check`, `severity`, `message` (safe) |
| `task.completed` | `stop_reason`, `counts` |
| `task.failed` | `error_code`, `message` (safe) |
| `task.cancelled` | `stop_reason` (`cancelled`) |
| `heartbeat` | `ts` (no `id`) |

Payloads never contain provider responses, raw tool output, headers, tokens,
API keys, database URLs or file paths. Details are fetched through the REST
endpoints, which apply the same authorization.
