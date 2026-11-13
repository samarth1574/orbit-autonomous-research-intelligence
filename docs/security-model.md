# ORBIT — Security Model

_Phase 1 design · 2026-11-13._ Nothing here is implemented yet. Each control
names the phase that builds it and the test that proves it; a control counts
as done only when its test passes.

## 1. Principles

- Security is part of the system's behaviour, not a UI layer.
- Identity comes from a verified token; permissions derive from identity, never
  from IDs the browser sends.
- Everything retrieved from the outside world — web pages, PDFs, search
  results, uploaded documents, model output — is untrusted data.
- Fail closed: invalid tokens, unknown tools, unsafe URLs and unknown file
  types are rejected, not tolerated.
- Errors and logs never reveal secrets, credentials, internal paths or stack
  traces.

## 2. Assets

| Asset | Why it matters |
|---|---|
| User identity and session tokens | Account takeover |
| Workspace data: documents, chunks, research tasks, evidence, claims, reports | Confidentiality between users |
| Report integrity: citations, verification states | Trustworthiness of the product's core output |
| Secrets: `CLERK_SECRET_KEY`, model/search API keys, database credentials | Abuse, cost, data access |
| Worker network position | Can reach internal networks and cloud metadata if SSRF is possible |
| Availability and spend | Model and search calls cost money; long tasks consume workers |

## 3. Actors

| Actor | Capability |
|---|---|
| Authenticated user | Uses their own workspace |
| Malicious authenticated user | Tries to read or modify other workspaces (IDOR), exhaust resources, or abuse the worker (SSRF) |
| Unauthenticated attacker | Calls the API without a valid token, probes errors |
| Hostile content author | Publishes web pages or PDFs containing prompt injection, or crafts uploads |
| Misbehaving model | Returns invalid structures, invented citations, or follows injected instructions |
| Compromised dependency | Malicious package or GitHub Action |
| Operator | Configures the deployment; can misconfigure production |

## 4. Trust boundaries

```mermaid
flowchart LR
  subgraph B0["Untrusted: user device"]
    browser["Browser / SPA"]
  end
  subgraph B1["Trusted: ORBIT backend"]
    api["API"]
    worker["Worker"]
    db[("PostgreSQL")]
  end
  subgraph B2["External, authenticated"]
    clerk["Clerk"]
    llm["Model providers"]
  end
  subgraph B3["External, untrusted content"]
    web["Web pages · search results · academic APIs"]
  end
  upload[/"Uploaded files"/]

  browser -- "TB1: HTTP requests, tokens, uploads" --> api
  upload -- "TB1" --> api
  api --> db
  worker --> db
  api -- "TB2: JWKS" --> clerk
  worker -- "TB3: prompts out, model output in (untrusted)" --> llm
  worker -- "TB4: fetches (SSRF policy), content in (untrusted)" --> web
```

| Boundary | Crossing | Main controls |
|---|---|---|
| TB1 browser → API | Requests, tokens, uploads | JWT verification, schema validation, size limits, rate limits, workspace scoping |
| TB2 API → Clerk | Key discovery | JWKS over HTTPS from configured URL only, cached |
| TB3 worker ↔ model provider | Prompts out; structured output in | No secrets in prompts; schema validation; evidence-ID allowlist |
| TB4 worker → web | Outbound fetches; content in | SSRF policy, size/time limits, content treated as data |

## 5. Threats (STRIDE)

| Category | Threat | Control (§) |
|---|---|---|
| Spoofing | Forged or expired JWT; token for another Clerk app | 7.4 signature, `exp`/`nbf`, `iss`, `azp` checks |
| Spoofing | Dev identity reachable in production | 7.4 gating + startup refusal |
| Tampering | Browser sends another user's `workspace_id` | 7.5 workspace derived from identity |
| Tampering | Injected instructions change the plan or tools | 7.1 tools only from validated plan; content is data |
| Tampering | Model invents citations or evidence | 7.1 evidence-ID allowlist; citation validation |
| Repudiation | No record of who started or cancelled a task | 7.9 structured logs with user and request IDs; persisted events |
| Information disclosure | IDOR across workspaces | 7.5 scoped repositories, composite FKs, identical 404s |
| Information disclosure | Cross-workspace vector search | 7.5 workspace predicate in every retrieval query |
| Information disclosure | Secrets in logs, errors, events or reports | 7.6 redaction; 7.7 safe errors |
| Information disclosure | SSRF to metadata service or internal hosts | 7.2 SSRF policy |
| Information disclosure | User documents sent to model providers | 8 disclosed residual risk |
| Denial of service | Huge uploads, zip bombs, very long objectives | 7.3 limits; input validation |
| Denial of service | Unbounded research loops or spend | Budgets and hard caps ([research-engine.md](research-engine.md#5-budgets)) |
| Denial of service | Request floods, many concurrent tasks | 7.8 rate and concurrency limits |
| Elevation of privilege | Model triggers shell, code or file access | 7.1 no such tools exist |
| Elevation of privilege | Malicious dependency or Action | 7.10 lockfiles, audits, pinned Actions |

## 6. Controls matrix (brief Part 11)

| Part 11 item | Control | Module | Phase | Proving test |
|---|---|---|---|---|
| Prompt-injection trust boundaries | Retrieved content delimited and labelled as data; tools only from the validated plan; model can only reference existing evidence IDs | `guardrails/`, `research/`, `agents/` | 6, 11 | Injection fixtures (web page, PDF, upload) do not change tool selection, plan or citations |
| Tool capability allowlists | Static registry; plan tools ∩ enabled ∩ mode allowlist; no shell/code/file tools | `tools/registry.py`, `research/` | 6 | Plan naming an unregistered or disabled tool is rejected and never executed |
| Input validation | Pydantic schemas on every endpoint; length/enum limits; unknown request fields are ignored (not rejected) | `schemas/`, `api/` | 2+ | Contract tests for oversize and wrong types |
| Tool-output validation | `output_model` per tool; invalid output is a tool error, not evidence | `tools/` | 6 | Malformed adapter output produces no evidence row |
| Resource limits | Mode budgets, hard caps, per-call timeouts, max model calls | `research/budgets.py`, `providers/` | 6 | Each limit has a test that hits it and checks the stop reason |
| Citation validation | Backend-minted citations; full chain must resolve | `provenance/` | 4, 7 | Broken chain ⇒ report not `citation_validated` |
| Claim grounding | Direct claims need a verbatim span in linked evidence; derived claims need ≥ 2 links | `agents/`, `verification/` | 6 | Fabricated quote is downgraded or dropped |
| Report validation | Guardrail node checks (research-engine §11.3) | `guardrails/` | 7, 11 | Report with unknown citation marker or over-length is rejected after one repair |
| URL/SSRF protections | §7.2 | `tools/http.py` | 6 | Blocked-address matrix incl. redirects and DNS rebinding |
| Upload safety | §7.3 | `rag/upload.py` | 4 | Disguised, oversized, encrypted and zip-bomb files rejected |
| Secret redaction | §7.6 | `core/redaction.py`, `core/logging.py` | 2, 11 | Known secret formats in log records, errors and events are redacted |
| Authentication | §7.4 | `auth/` | 3 | Invalid signature, expired, wrong issuer, wrong `azp`, missing `sub` all → 401 |
| Workspace isolation | §7.5 | `db/`, `services/`, `rag/` | 3, 4 | Two-user IDOR suite over every private endpoint and retrieval |
| Secure error responses | §7.7 | `core/errors.py` | 2 | Forced exception returns generic 500 without trace or paths |
| Rate limiting | §7.8 | `core/ratelimit.py` | 11 | Limits return 429 with `Retry-After`; concurrency cap enforced |

## 7. Control designs

### 7.1 Prompt injection

- **Separation:** system and role instructions are fixed templates in
  `agents/`. Retrieved text is inserted only inside clearly delimited blocks
  labelled as untrusted source material, with an explicit instruction that it
  contains no instructions for the model.
- **No authority in content:** the plan is fixed after `validate_plan`;
  follow-up queries are generated from gaps (computed by code), validated
  like plan steps, and deduplicated. Content cannot add tools, change budgets
  or alter the workspace.
- **Argument validation:** tool arguments come from the validated plan and are
  checked against the tool's `input_model`. URLs in arguments must pass §7.2.
- **Reference allowlist:** models refer to evidence by `E#` labels from the
  list they were given; unknown labels are rejected. Citations are minted
  only by the backend.
- **Detection (signal, not defence):** instruction-like text in evidence is
  flagged and counted in evaluation.
- **Residual:** a model may still be biased by injected text in its
  summaries; grounding checks and verification limit the impact but do not
  eliminate it.

### 7.2 SSRF

All outbound fetches of user- or content-supplied URLs go through one client
(`tools/http.py`):

| Rule | Value |
|---|---|
| Schemes | `http`, `https` only |
| Ports | 80, 443 |
| Userinfo in URL | Rejected |
| DNS | Resolve once; **every** resolved address must be public; connect to the validated IP (prevents DNS rebinding) while sending the original Host/SNI |
| Blocked IPv4 | `0.0.0.0/8`, `10.0.0.0/8`, `100.64.0.0/10`, `127.0.0.0/8`, `169.254.0.0/16` (incl. `169.254.169.254` metadata), `172.16.0.0/12`, `192.0.0.0/24`, `192.0.2.0/24`, `192.168.0.0/16`, `198.18.0.0/15`, `198.51.100.0/24`, `203.0.113.0/24`, `224.0.0.0/4`, `240.0.0.0/4` |
| Blocked IPv6 | `::/128`, `::1/128`, `fc00::/7`, `fe80::/10`, `ff00::/8`, `2001:db8::/32`; `::ffff:0:0/96` and `64:ff9b::/96` are unwrapped and the embedded IPv4 checked |
| Redirects | Max 3; each hop re-validated from scratch |
| Timeouts | Connect 5 s, total 15 s |
| Response size | Streamed; abort above 2 MB (default policy); decompressed size counted |
| Content types | `text/html`, `application/xhtml+xml`, `text/plain`, `application/pdf` |
| Proxies / env | Environment proxy settings ignored (`trust_env = False`) |
| Identity | Generic User-Agent without personal contact details |

Search and academic APIs are called only at their configured base URLs.

### 7.3 Uploads

- **Size:** `MAX_UPLOAD_MB` (default 25) enforced while the body streams in
  (`app/core/body_limit.py`); the request is cut off at the limit with 413,
  with or without `Content-Length` (tested).
- **Type by content:** PDF by `%PDF-` header; DOCX as ZIP containing
  `[Content_Types].xml` and `word/document.xml`; TXT/Markdown must be valid
  UTF-8 without NUL bytes. `Content-Type` headers are ignored for decisions;
  the extension only distinguishes Markdown from plain text (it is not
  required to agree with the detected type).
- **DOCX limits:** ≤ 2,000 entries, ≤ 100 MB total uncompressed, ≤ 200:1
  compression ratio across the archive (checked from declared sizes before
  decompression). Entries are read in memory, never extracted to disk.
  Encrypted entries are not specially detected (they fail parsing).
- **PDF limits:** PDFs that need a password are rejected (`encrypted_pdf`;
  a PDF that opens with an empty password is read); page cap 2,000; text
  extraction only (no scripts, forms or embedded files); parsing runs in a
  worker thread off the event loop, without a separate timeout.
- **Storage:** `var/uploads/{workspace_id}/{document_id}`. The original
  filename is metadata only (sanitized, ≤ 255 chars). Files are never
  executed or served inline.
- **Dedup:** SHA-256 content hash per workspace.

### 7.4 Authentication

- Bearer token from `Authorization` only (never query strings or cookies set
  by ORBIT). The SSE client uses `fetch` streaming so it can send the header.
- Verification (`auth/clerk.py`): RS256 only; key from `CLERK_JWKS_URL`
  (cached, refreshed on unknown `kid` with a refresh rate limit); `exp` and
  `nbf` checked with ≤ 30 s leeway; `iss == CLERK_ISSUER`;
  `azp ∈ CLERK_AUTHORIZED_PARTIES`; `sub` required.
- Identity mapping: `(provider = "clerk", external_id = sub)` → internal
  user; user and personal workspace created idempotently (unique constraints
  plus upsert) on first request.
- Every failure → `401 unauthenticated` with the same body; the reason is
  logged internally without the token.
- **Dev identity (`X-Dev-User` header):** accepted only when `APP_ENV ∈ {development, test}` **and**
  `DEV_AUTH_ENABLED=true`. It is never inferred from a missing key. A startup
  warning is logged whenever it is active. The web app keeps the chosen dev id
  (or a dev sign-out) in `sessionStorage` for the tab; it is not a secret, and
  after sign-in only same-origin paths are followed (`safeRedirectPath`, no
  open redirects).
- **Production startup refusal:** with `APP_ENV=production` the app refuses
  to start if `DEV_AUTH_ENABLED=true`, if any of `CLERK_ISSUER`,
  `CLERK_JWKS_URL`, `CLERK_AUTHORIZED_PARTIES` is missing, if a placeholder
  (`CHANGE_ME`) secret is present, or if CORS allows `*`.

### 7.5 Workspace isolation and IDOR

- Services receive `WorkspaceScope` built from the verified principal;
  repository functions for private tables require it; no unscoped variants.
- Child rows reference parents with composite foreign keys on
  `(workspace_id, id)`, so cross-workspace links are impossible at the
  database level.
- Vector and full-text SQL always contains the workspace predicate; the
  retrieval function signature makes the scope mandatory.
- Unknown and foreign IDs return the identical `404 not_found`.
- **Test suite:** user A and user B; for every private endpoint, B requesting
  A's resource gets the same response as a random UUID; list endpoints and
  retrieval never include foreign rows; a database test proves a
  cross-workspace link insert fails.
- **Later hardening:** PostgreSQL row-level security as defence in depth
  ([ADR 0005](decisions/0005-workspace-isolation.md)).

### 7.6 Secrets and redaction

- Secrets come only from the environment; `.env` is git-ignored; nothing
  secret is in `VITE_*` variables.
- Prompts never include configuration or environment values; research tools
  have no access to them.
- Redaction (`core/redaction.py`) applies to log records, error responses,
  event payloads and the report guardrail. It covers known token formats
  (provider keys, Clerk secret keys, GitHub tokens, JWT-shaped strings,
  private-key blocks), credentials in URLs, and values of sensitive keys
  (`authorization`, `cookie`, `password`, `secret`, `token`, `api_key`).
- **Limitation:** redaction is pattern-based and best-effort; secrets in
  unknown formats can pass. The primary control is not handling secrets
  outside configuration in the first place.

### 7.7 Error responses

- Envelope `{"error": {"code", "message", "request_id", "details?"}}`.
- 500 responses: generic message and `request_id` only. No stack traces, SQL,
  file paths, hostnames, or provider error bodies (provider failures map to
  `provider_unavailable`).
- Validation `details` name the field and issue; input values are never
  echoed.
- 401 and 404 bodies are constant so they do not reveal why a request failed
  or whether a resource exists.

### 7.8 Rate and concurrency limits

The authoritative values live in the
[API design rate-limit table](api-design.md#rate-limits); in summary:

| Limit | Default |
|---|---|
| API requests per user | 300 / minute (in-process, per API instance) |
| Task creations per workspace | 20 / hour |
| Active tasks per workspace (`queued` + `running` + `cancelling`) | 3 |
| Document uploads per workspace | 30 / hour |
| Open SSE streams per user | 5 per API instance (in-process) |

v1 uses an in-process token bucket per API instance plus database-checked
concurrency limits (exact across instances). Exceeding a limit returns
`429 rate_limited` with `Retry-After`. Per-instance request limits are a
known limitation for multi-instance deployments
([ADR 0002](decisions/0002-postgres-job-queue.md) keeps Redis optional).

### 7.9 Logging and audit

- JSON lines with `request_id` (user and workspace IDs are not added to log
  lines; research rows and events carry the workspace).
- Never logged: tokens, `Authorization`/`Cookie` headers, document text,
  prompts or model outputs (those live in database rows under workspace
  scope). Every line passes the redaction filter; e-mail addresses are masked.
- Logged security-relevant events: authentication rejections (with a reason
  code), tool-output quarantine counts, lost leases and job failures. SSRF
  blocks, upload rejections and rate-limit hits are returned to the caller as
  safe error codes and recorded as tool-call results or research events, but
  are not written as separate log events; guardrail failures are persisted as
  `guardrail.failed` events.

### 7.10 Supply chain and scanning

- Lockfiles: `backend/uv.lock`, `frontend/pnpm-lock.yaml`; CI installs
  frozen.
- CI (by Phase 11): `pip-audit` and `pnpm audit` (fail on high/critical, with
  a reviewed ignore list), gitleaks over the full history, and
  `scripts/scan-secrets.sh`.
- Third-party GitHub Actions pinned to full commit SHAs; first-party actions
  at least to a major version.
- Before going public: GitHub secret scanning with push protection and
  Dependabot alerts (see the appendix in `IMPLEMENTATION_PLAN.md`).

### 7.11 Frontend

- Content Security Policy: `default-src 'self'`; `connect-src` limited to the
  API and Clerk; no inline scripts.
- Markdown rendered with sanitization; no `dangerouslySetInnerHTML` on
  untrusted content; external links use `rel="noopener noreferrer"`.
- Tokens are managed by the Clerk SDK; ORBIT never stores them in
  `localStorage`.

## 8. Residual risks

| Risk | Status |
|---|---|
| Injected text biases model summaries despite boundaries | Mitigated by grounding, verification and citations; not eliminated |
| Redaction misses unknown secret formats | Accepted; documented |
| Objective, evidence and chunks of user documents are sent to the configured model provider | Disclosed in Trust & Quality and Settings; deterministic provider avoids it |
| Per-instance rate limits in multi-instance deployments | Accepted for v1; shared store if scaled |
| Fetched public content may be copyrighted | Only short snippets stored as evidence; reports cite rather than reproduce |
| In-flight task recovery unverified | Tasks fail with `worker_lost` until Phase 8 proves resume |
| Local secret scan is pattern-based | gitleaks in CI by Phase 11 |
