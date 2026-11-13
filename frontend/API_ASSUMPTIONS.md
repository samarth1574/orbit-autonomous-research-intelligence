# API assumptions (frontend ↔ backend alignment)

_Written 2026-11-13 against [docs/api-design.md](../docs/api-design.md) while the
backend is built in parallel. The frontend has not yet run against a real API._

Every response is validated with Zod (`src/lib/api/schemas.ts`). Contract-fixed
fields (ids, statuses, modes, counts, timestamps) are strict; vocabularies the
docs do not pin down consistently are accepted as strings or records and
labelled defensively. A response that fails validation surfaces as
`invalid_response` (with the failing field paths) instead of rendering wrong data.
Items marked **ALIGN** need a backend decision or change.

## 1. Cross-cutting

| Concern | Frontend behaviour |
|---|---|
| Base URL | `VITE_API_BASE_URL` + `/api/...` |
| Auth | Clerk: `Authorization: Bearer <getToken()>` on every call except `/api/health` and `/api/ready`. Dev: `X-Dev-User: <id>` instead (ids match `^[a-z0-9][a-z0-9_-]{1,63}$`). Never in query strings. |
| Request id | Sends `X-Request-ID: <uuid v4>` on every request (matches `^[A-Za-z0-9-]{8,64}$`); shows `error.request_id` (or the response header) in error panels. |
| Cookies | `credentials: "omit"`. |
| Errors | Parses `{"error": {"code", "message", "request_id", "details?"}}`. `request_id` may be null. `details[]` entries may have `field`, `issue`, both, or extra keys (e.g. `existing_document_id`). `Retry-After` may be seconds or an HTTP date. Non-envelope errors get a generic message per status. |
| Retries | GET queries retry transient failures (network, 408, 5xx except 501) up to twice; never 4xx or 429. |
| Ids / time | Ids are non-empty strings (UUID format not enforced). Timestamps are ISO-8601 strings; `null` is accepted where the docs say "or null". |
| Pagination | `{items, next_cursor}`; `next_cursor: null` ends the list. `limit` 20 for history/documents, 100 for evidence/claims. |

**ALIGN 1 — error detail model.** `backend/app/schemas/errors.py` declares
`ErrorDetail.field: str` (required), but the design says non-field reasons use
`{"issue": "<reason>"}` and `409 duplicate_document` adds `existing_document_id`.
The frontend accepts all three; the backend model should make `field` optional
and allow extra keys.

**ALIGN 2 — CORS.** The API must allow request headers `Authorization`,
`X-Dev-User`, `X-Request-ID`, `Idempotency-Key`, `Last-Event-ID`,
`Cache-Control`, `Content-Type`, `Accept`, and **expose** `X-Request-ID`,
`Content-Disposition` (export filenames) and `Retry-After` (rate-limit copy).

## 2. Endpoints consumed

| Endpoint | Used by | Fields read |
|---|---|---|
| `GET /api/health` (no auth) | Settings | `status`, `service`, `version` |
| `GET /api/ready` (no auth) | Settings | `status` (`ready`/`not_ready`), `checks{name: status}`; a `503` body is treated as data |
| `GET /api/auth/me` | Settings | `user{id, display_name, email, avatar_url}`, `workspace{id, name, role}`, `auth.provider` |
| `GET /api/research` | Dashboard, sidebar, History | page of TaskSummary; query `q`, `status`, `mode`, `created_after`, `created_before`, `limit`, `cursor` |
| `POST /api/research` | New Research | body `{objective, mode, sources{web, academic, documents}, document_ids?}`, header `Idempotency-Key`; response `202 {task: TaskSummary, links?}` (only `task.id` is required) |
| `GET /api/research/{id}` | Workspace | TaskSummary + `budgets`, `budget_usage`, `options`, `plan`, `steps[]`, `gaps[]`, `last_event_seq`, `error` |
| `GET /api/research/{id}/stream` | Workspace | SSE, see §4 |
| `GET /api/research/{id}/report` | Report, Intelligence | see §3.3; `409` with issue `report_not_ready` → "not ready" state |
| `POST /api/research/{id}/cancel` | Workspace header | `202` (body ignored); `409 task_not_cancellable` shown as an error |
| `GET /api/research/{id}/quality` | Overview, Intelligence, Claims, Conflicts | see §3.4 |
| `GET /api/research/{id}/provenance` | Provenance | `nodes[]{id, kind, ref_id, ref_key, label, attributes}`, `edges[]{id, from, to, kind}`, `truncated`; query `focus`, `depth` |
| `GET /api/research/{id}/claims/{claim_id}` | Claim detail | see §3.2 |
| `GET /api/research/{id}/claims` | Claims tab | page of claim summaries, see §3.2 |
| `GET /api/research/{id}/evidence` | Evidence Explorer, evidence drawer | page of EvidenceItem |
| `GET /api/research/{id}/conflicts` | Conflicts tab | see §3.5 |
| `GET /api/research/{id}/export/markdown` · `/export/json` | Export buttons | body as Blob; filename from `Content-Disposition` (sanitized; fallback `orbit-report-<id>.<ext>`) |
| `GET /api/documents` | Sources, New Research (document picker) | page of Document; query `q`, `status`, `limit`, `cursor` |
| `POST /api/documents` | Sources | multipart `file` + optional `title` (≤ 300); `202 {document}`; handles `409 duplicate_document`, `413`, `415`, `429 upload_rate` |
| `DELETE /api/documents/{id}` | Sources | `204` |
| `GET /api/analytics/overview?window=7d\|30d\|90d` | Dashboard, Analytics | `totals{tasks_created, tasks_completed, sources_collected, claims_verified, conflicts_detected}`, `activity[]{date, tasks_created, tasks_completed}`, `by_mode`, `sample_size`, `low_sample` |
| `GET /api/evaluations/summary` | Trust & Quality | `suites[]{suite, latest{status, generation_mode, metrics, thresholds, dataset_version, code_version, completed_at} \| null}`, `live{status, reason}` |

`GET /api/documents/{id}` is implemented in the client but not used by a screen yet.

## 3. Shapes and judgement calls

### 3.1 Tasks and history

- **ALIGN 3 — objective length.** api-design.md and the DB CHECK allow 10–4000
  characters; research-engine.md (§3, §5.1) validates ≤ 2,000. The form enforces
  **10–2,000 after trimming** (the stricter bound). Lift it to 4,000 only if the
  engine accepts 4,000.
- **ALIGN 4 — repeatable filters.** "`status`, `mode` (repeatable)" is ambiguous;
  the UI sends at most one `status` and one `mode`. Repeated params would work in
  the client (`?mode=quick&mode=deep`) if the API supports them.
- `created_after` / `created_before` are ISO-8601 UTC instants for the start/end
  of the selected local calendar day. `q` is capped at 200 characters by the input.
- `plan.sub_questions[]` accepted as `{id, text}` objects or plain strings;
  `plan.completion_criteria[]` as `{sub_question_id, criterion}` or strings; `plan.title` may be null.
- `steps[].kind`: `planned` | `followup`; `steps[].status`: `pending`, `running`,
  `completed`, `skipped`, `failed` (unknown values render humanized).
- `gaps[].priority` is in [0, 1] and compared with θ = 0.35; `gaps[].status` is free text (e.g. `open`, `addressed`).
- `budgets` / `budget_usage` are open records. Limit keys `max_*` are paired with
  usage keys `plan_revisions`, `tool_calls`, `model_calls`, `followup_rounds`,
  `sources`, `evidence`, `claims_verified`, `runtime_seconds` (otherwise
  `max_<x>` → `<x>`). Without `runtime_seconds`, runtime is derived from
  `started_at`/`completed_at`. **ALIGN 5:** please confirm these usage key names.
- `options`: `{web?, academic?, documents?, document_ids?}`.
- **ALIGN 6 — mode budgets before creation (resolved).** New Research and
  Settings read `GET /api/research/modes` and show the budgets the server
  enforces; if that call fails they fall back to the documented defaults
  (research-engine.md §5.1) and say so.

### 3.2 Claims

- **ALIGN 7 — claim list item** (not specified): assumed
  `{id, text, claim_type, importance, verification_status, confidence?, citation_labels?}`.
  No server-side filters are assumed; status/importance filtering is client-side over loaded pages.
- `importance` vocabulary differs between docs (`central|supporting|peripheral`
  in research-engine.md, `critical|high|medium|low` in database-design.md); both are labelled.
- `confidence` accepted as `{overall, components{…}}` or a flat
  `{overall, evidence_strength, …}` record; component values may be null.
- Claim detail: `evidence[]{relation, strength?, rationale?, evidence: EvidenceItem}`,
  `verifications[]{status, method, generation_mode, rationale?, created_at?}`,
  `conflicts[]{id, conflict_type, resolution, summary?}`, `citation_labels[]`, `provenance_path[]`.
  `method = deterministic` is shown as "Deterministic check", never as AI-verified.

### 3.3 Report and citations

- **ALIGN 8 — citation markers.** The UI assumes section Markdown contains
  bracketed display labels — `[3]` or `[1, 4]` — whose labels exist in
  `citations[]`. Only known labels become buttons; anything else stays text.
  Please confirm (vs. `[E3]`, footnotes or other syntax).
- `citations[].label` accepted as string or number (normalised to string);
  `validation_status` `valid` is green, anything else is flagged.
- Raw HTML in section Markdown is dropped and images are not rendered.
- "Rejected" report ⇔ `guardrails.passed = false`; `guardrails.checks[].status` like `passed`/`failed`/`warning`.
- `reproducibility` is rendered generically as key/value pairs.
- `409 conflict` is read as "not ready" when `details` contain `report_not_ready`
  (or when the code is `conflict`).

### 3.4 Quality

- `coverage.ratio` may be null (no sub-questions). `confidence.overall` may be null.
- **ALIGN 9 — open metric objects.** `source_diversity` and `source_quality` are
  `{...}` in the docs. They are rendered generically: numbers in [0, 1] whose key
  looks like a ratio/score as meters, other numbers as stats, nested numeric
  maps as bar lists, strings as text. Fixing the keys would allow a tailored design.
- `verification` is `{status: count}`; `conflicts.by_type` / `by_resolution` are `{key: count}`.
- `stopping.limits` / `stopping.budget_usage`, when empty, fall back to the task's `budgets` / `budget_usage`.
- `final = false` shows a "Provisional" badge.

### 3.5 Conflicts, evidence, provenance

- **ALIGN 10 — conflict list** is documented as `200` (not "page"): a bare array
  or `{items}` is accepted. Item: `{id, conflict_type, resolution, severity?,
  summary?, claim_ids?, members?[{claim_id, evidence_id?, position?}], analysis?}`.
  `genuine` and `genuine_contradiction` are both labelled.
- **ALIGN 11 — evidence by id.** There is no `GET /evidence/{id}`; the evidence
  drawer pages through `/evidence?limit=100` (≤ 300 items by the hard cap) to
  find an item. A by-id endpoint would make citation clicks one request.
- `EvidenceItem.locator` keys read: `page`, `section_path`, `char_start`/`char_end`, `url_fragment`.
- Provenance node kinds: both `plan_step` and `step` are handled; edge kinds are
  displayed as sent. The explorer starts from `report_section` nodes (falls back
  to `objective`), and requests `depth=6` with `focus=<kind>:<ref_id>`
  (`claim:…`, `evidence:…`), otherwise `depth=3` without `focus`.

### 3.6 Documents, analytics, evaluations

- Document statuses `pending|processing|ready|failed`; the list polls every 3 s
  while any document is pending or processing. Client-side checks: size
  ≤ `VITE_MAX_UPLOAD_MB`, extension `.pdf|.txt|.md|.markdown|.docx` (the server's
  byte-based detection stays authoritative).
- **ALIGN 12 — `by_mode`** assumed `{quick: n, standard: n, deep: n}` (tasks
  created); an object per mode is reduced to its `tasks_created`.
- `activity[].date` is a `YYYY-MM-DD` UTC day; days are plotted exactly as sent (no gap filling).
- Evaluation `metrics`/`thresholds` are maps of scalars; `live.status` is never shown as passed unless it is `passed`.

## 4. Server-Sent Events

- Request: `GET /api/research/{id}/stream` with `Accept: text/event-stream`,
  `Cache-Control: no-cache`, auth header, and `Last-Event-ID` when resuming.
  `?after=` is never used.
- Frames: `id: <seq>`, `event: <type>`, `data: {"seq", "task_id", "type", "created_at", "payload"}`.
  Resume position is the last `id:` seen (falls back to `seq`). Events with
  `seq ≤` the last seen are dropped as replay duplicates; `task_id` mismatches are ignored.
- Heartbeats: both `event: heartbeat` without `id` (api-design.md) and `:` comment
  lines (ADR 0008) are accepted and never advance the resume position.
- `retry:` sets the base reconnect delay (default 3000 ms). Backoff doubles per
  consecutive failure up to 30 s with ±20 % jitter and honours `Retry-After`;
  after 8 consecutive failed reconnects the UI offers a manual reconnect. If nothing
  arrives for 45 s (three missed heartbeats) the client reconnects.
- Fatal (no reconnect): any 4xx except 408/429, and 501. Transient: network errors, 408, 429, other 5xx.
- A clean close **without** a terminal event triggers a reconnect; `task.completed`,
  `task.failed` and `task.cancelled` end the stream.
- **The timeline depends on replay:** connecting without `Last-Event-ID` must
  replay all persisted events (also for finished tasks) and then close. There is
  no REST endpoint for past events.
- `last_event_seq` on the task detail is used to avoid refetching resources for
  replayed events the REST data already reflects.
- Payload fields read (all optional): `mode`, `generation_mode`, `worker_attempt`,
  `plan_version`, `title`, `sub_question_count`, `step_count`, `reason`,
  `added_steps`/`removed_steps` (number or array), `step_id`, `kind`, `tool`,
  `status`, `result_count`, `duration_ms`, `evidence_id`, `source_id`,
  `evidence_type`, `new_count`, `claim_id`, `importance`, `claim_type`, `gap_id`,
  `priority`, `description`, `followup_index`, `conflict_id`, `conflict_type`,
  `claim_ids`, `method`, `report_id`, `version`, `citation_validated`,
  `word_count`, `check`, `severity`, `message`, `stop_reason`, `counts`, `error_code`.
- Status is patched locally from `task.started` (running), `task.completed`,
  `task.failed`, `task.cancelled` (+ `stop_reason`), then refetched.

## 5. Generation mode

`generation_mode` is read on tasks, reports, verifications, quality and
evaluation runs. `deterministic` always renders a visible "Deterministic" badge;
tasks and reports also show a "Deterministic demo — not real research" banner.

## 6. Cross-check with the in-progress backend models

On 2026-11-13 `backend/app/schemas/research.py` and `backend/app/api/stream.py`
(work in progress, read only) were compared with the frontend schemas. A
contract test (`src/lib/api/schemas.test.ts`) parses those shapes.

- Compatible as-is: integer citation labels (`ReportSection.citation_labels`,
  `ReportCitation.label`, `ClaimDetail.citation_labels`), flat claim
  `confidence` with `overall`, `ConflictList {items}`, provenance edges serialized as
  `from`, extra fields (`step_key`, `gap_type`, `evidence_count`, `flags`,
  `quality`, `analysis`, `by_status`, `verification`), the SSE wire format
  (`retry: 3000`, `id`/`event`/`data`, `event: heartbeat` without `id`) and the event names.
- Adapted in the frontend: `ReportCitation.section_key` may be null (falls back to
  `section_keys[0]`); `ReportView.status` (`validated`/`rejected`) is read;
  `quality.coverage.per_question` is rendered when it holds numbers or `{score}` objects.
- Still open: ALIGN 1 (`ErrorDetail.field` is required in `schemas/errors.py`),
  ALIGN 3 (the request model allows 4,000 characters, the engine 2,000),
  ALIGN 5 (`budget_usage` comes from `task.usage`; there is no `claims_verified`
  or `runtime_seconds` counter, so those meters show "—" and runtime is derived
  from timestamps), ALIGN 7 (`ClaimSummary` has no `citation_labels`; list badges
  then stay empty), ALIGN 8 (citation marker syntax in section Markdown).
