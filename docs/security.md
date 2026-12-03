# ORBIT — Security (as built)

_Updated 2026-11-13, Phases 11–12._ This is the implemented security
architecture: what each control does, where it lives and which test proves it.
The threat model, actors and trust boundaries it was designed from are in
[security-model.md](security-model.md); what is not yet proven is in
[known-limitations.md](known-limitations.md).

Security controls run in the backend. The frontend shows their results
(validation status, citation integrity, development-identity banner) but a UI
badge is never a control.

## 1. Authentication

| Control | Implementation | Proof |
|---|---|---|
| Clerk session tokens verified server-side | RS256 only; JWKS fetched from the configured issuer and cached; `iss`, `exp`, `nbf`, `iat`, `sub` and `azp` (against `CLERK_AUTHORIZED_PARTIES`) checked; `none`/HMAC rejected | `app/auth/clerk.py`; `tests/test_clerk.py` (valid token, invalid claims, `none`/HS256, tampered signature, missing `kid`, key rotation, JWKS outage → 401) |
| Unknown signing key | One rate-limited JWKS refetch, then reject | `test_unknown_kid_refetches_at_most_once_per_interval` |
| Browser-supplied user IDs are never trusted | The principal comes only from a verified token (or the gated dev identity); internal user and workspace IDs are looked up from the verified subject | `app/auth/dependencies.py`, `app/services/identity.py` |
| Development identity | `X-Dev-User` is honoured only when `APP_ENV` is `development`/`test` **and** `DEV_AUTH_ENABLED=true`; never because Clerk keys are missing; production refuses to start with it enabled; the UI shows a "Development identity" banner | `Settings.dev_auth_active`; `tests/test_authentication.py`, `tests/test_config.py::test_unsafe_production_configuration_is_refused` |
| Uniform 401s | Every rejection has the same body, so tokens cannot be probed | `test_every_rejection_has_the_same_body` |

Real Clerk sign-in against a Clerk instance is **not yet verified** (no
credentials); verification is tested with locally generated RSA keys and a
fake JWKS endpoint.

## 2. Authorization and workspace isolation

- Every private table carries `workspace_id NOT NULL`; research and document
  children reference their parents with composite `(workspace_id, id)` foreign
  keys, so such a row cannot point into another workspace even through a bug
  (the database refuses it). Exceptions: `jobs` carries `workspace_id` but
  references its task or document by ID without a foreign key (queue rows
  outlive deletions), and LangGraph checkpoints (keyed by task ID, no
  `workspace_id`) are only read by the worker and are deleted when a run
  finishes.
- Services take a `WorkspaceScope` derived from the principal; there is no
  unscoped query path for private data. Vector and full-text retrieval put
  the workspace predicate in SQL.
- Foreign and unknown IDs return the **same** `404 not_found` body.
- The report validator re-checks ownership of every cited evidence row,
  source and claim (`workspace_ownership` check), and evidence normalization
  quarantines document items whose chunk is not in the task's workspace.

Proof: two-user IDOR checks over every research endpoint (detail, report,
claims, claim detail, evidence, evidence item, conflicts, quality, provenance,
Markdown/JSON export, cancel, stream) in
`tests/db/test_research_api_db.py::test_research_lifecycle_over_http`;
documents and retrieval in `tests/db/test_documents_db.py`
(`test_foreign_documents_are_indistinguishable_from_unknown`,
`test_retrieval_never_crosses_workspaces`); foreign chunks in
`tests/db/test_guardrails_db.py::test_document_items_from_another_workspace_are_quarantined`;
restart isolation in `test_results_survive_an_api_restart`.

Two **live** Clerk identities have not been exercised (blocked on
credentials); isolation is proven with dev identities through the same
dependency chain.

## 3. Prompt injection

The defence is architectural; detection is only a signal.

1. **Planning never sees retrieved text.** The planner gets the objective,
   its analysis and the allowlisted tool descriptions — so instructions in a
   source cannot change which tools run.
2. **Trusted instructions and untrusted data are separated.** Instructions
   are only in the system prompt. Retrieved text and claims derived from it
   are only in the user message, inside `<evidence>` / `<claim>` / `<findings>` blocks
   whose contents are escaped (`<`, `>`, `&`), so a source cannot close the
   block, forge a new one or break the metadata quoting. The system prompt
   declares both blocks untrusted data (`app/agents/llm.py`).
3. **Models refer to things by label.** Evidence is `E#`, claims are `C#`;
   both are minted by the backend. Unknown labels are dropped; models never
   see or produce database IDs.
4. **Verification is authoritative.** The narrator writes `[C#]`; the backend
   replaces it with the verified status qualifier and limitation
   (`app/research/report_format.py`), and strips any status label or
   limitation note the model wrote itself. The validator then requires each
   line's status wording to be exactly the rendered qualifiers of its claims
   (`status_language_authoritative`) and every cited finding line to reference
   a claim (`cited_statements_grounded`), so model text cannot state or
   upgrade a verification status.
5. **Signals.** Retrieved text is checked for nine attack classes (override
   instructions, prompt or secret exfiltration, command execution, file
   access, objective hijack, tool invocation, citation forgery, verification
   override — `app/research/injection.py`). Flagged evidence is kept as
   evidence (a source containing instructions is itself a finding), never
   mined for claims, and withheld from the report's evidence excerpts; any
   echo in the narrative fails the `no_echoed_instructions` guardrail.

Proof: `tests/test_guardrails.py` (every attack class detected, ordinary
research prose not flagged, hostile evidence cannot close or forge a block,
narrator sees findings as data, legitimate `[E#]` narrative markers are not
treated as injection); `tests/db/test_research_db.py::test_injected_instructions_are_flagged_and_never_reach_the_report`.

Limitation: pattern signals can be evaded by paraphrase, encoding or other
languages; the architectural controls above do not depend on them.

## 4. Tool boundary

- The registry accepts only read-only capabilities (web search, academic
  search, URL fetch, knowledge-base search, document search) and refuses any
  other at construction. There is no shell, code execution, filesystem,
  secret, database-write or arbitrary-HTTP tool to call.
- Plans are validated against the registry; unknown tools are rejected, a
  plan with no executable step is revised once (budget permitting) and then
  fails safely with `plan_invalid`.
- Every call has validated input, a timeout and contained errors; every
  result item is validated and **quarantined** with a reason code when it is
  malformed, empty, of the wrong source kind, missing or carrying an invalid
  URL, future-dated, oversized, carrying unexpected fields, or a duplicate
  (`app/tools/validation.py`). Quarantine counts appear in the step's call log
  and the `tool.called` event.

Proof: `tests/test_guardrails.py` (15 malformed-item cases, duplicates,
non-read-only capabilities refused, `shell_exec`/`python`/`read_file`/
`sql_query`/`http_post` blocked); `tests/db/test_research_db.py::test_plan_revisions_are_bounded_and_unknown_tools_never_run`;
`tests/tools/test_registry_integration.py`.

## 5. SSRF

URL extraction and every network adapter go through `GuardedAsyncClient`
(`app/tools/http.py`):

- `http`/`https` only; no credentials in URLs; default ports only unless an
  API policy allows more; host allowlists for API adapters.
- Every resolved address must be public (IPv4 and IPv6 private, loopback,
  link-local, CGNAT, multicast, reserved, cloud metadata, IPv4-mapped/
  embedded IPv6, legacy IPv4 forms); hostname blocklist for `localhost`,
  `.internal`, `.local`, ….
- **DNS pinning**: the connection is made to the validated IP, so DNS
  rebinding between check and connect is blocked.
- Redirects are followed manually (bounded) and every hop is re-validated;
  credentials are not forwarded across hosts; cookies are never stored.
- GET only; content-type allowlist; response size capped (declared,
  streamed and decompressed), unknown encodings refused; total deadline.

Proof: 39 tests in `tests/tools/test_http.py` (blocked-address matrix,
private resolution never reaches the transport, rebinding blocked at connect
time, redirect revalidation, size caps, non-GET refused, cookies) and
`tests/tools/test_url_extract.py`. Residual: egress control at the network
layer (a firewall or proxy) is still recommended in production.

## 6. Uploads

Type is detected from content, not the filename or `Content-Type`; size
limit; ZIP containers must be real DOCX and are checked for compression bombs
before decompression; encrypted PDFs fail safely; storage paths are built
from IDs, never from the uploaded filename. Proof:
`tests/test_rag_units.py`, `tests/db/test_documents_db.py`.

### Scans and OCR

PNG, JPEG and TIFF uploads, and PDF pages without a text layer, are read with
Tesseract ([document-ai.md](document-ai.md)). The new decoder and subprocess
are bounded:

- **Images are validated before storage.** The magic bytes must be backed by
  a header Pillow reads as the same format, with at most 80 M pixels
  (`MAX_IMAGE_PIXELS`, below Pillow's own 89.5 M decompression-bomb
  threshold so ORBIT's clear `image_too_large` applies first). A bare
  signature, a truncated header or a well-formed header that claims
  30 000 × 30 000 pixels is a 415 at upload (`sec-upload-003`, `-004`,
  `-012`); a real scan named `.pdf` is accepted as an image (`sec-upload-093`).
- **Decoding is bounded again**: per frame (multi-page TIFF, at most
  `OCR_MAX_PAGES`) and, for PDFs, the rendered size of a page is computed from
  its MediaBox before pdfium allocates a bitmap, so a huge page cannot
  exhaust memory.
- **The subprocess cannot be steered by input.** A fixed argument vector, no
  shell, the image on stdin, a timeout (`OCR_TIMEOUT_SECONDS`), and
  `OCR_LANGUAGES` validated against `^[a-z_]{3,16}(\+[a-z_]{3,16}){0,4}$`
  (no flags, paths or separators). `TESSERACT_CMD` is operator
  configuration, like `DATABASE_URL`.
- **Recognised text is untrusted** and handled exactly like a PDF text layer
  (chunking, injection flagging, escaped data blocks). The document API
  returns only an OCR summary (engine, pages, confidences), never the text.
- **No silent empty documents**: a missing binary, a timeout or an empty
  recognition fails the document with a stable code (`ocr_unavailable`,
  `ocr_timeout`, `ocr_page_limit`, `image_too_large`, `empty_content`).

Proof: `tests/test_ocr.py`, `tests/db/test_documents_db.py`, security-v1
upload cases.

## 7. Citation integrity and report guardrails

After every synthesis attempt the validation pipeline
(`app/research/validation.py`) runs schema → claim grounding → verification
alignment → citation integrity → workspace ownership → confidence → safety
and returns `VALID`, `WARNING` or `BLOCKED` with per-check status
(passed/failed/skipped), violations, warnings, reasons, a repaired flag and
counters (citations total/valid/invalid/orphan/unsupported). Citation chains
are re-read from the database: Citation → Evidence → Source → Task →
Workspace. A failed critical check blocks the report; one repair attempt
drops what cannot be trusted; a second failure fails the task with
`guardrail_failed`.

**Exports cannot bypass this**: Markdown and JSON exports return
`409 report_not_validated` for a blocked report.

Proof: `tests/db/test_guardrails_db.py` (clean run is VALID with consistent
counters; each of fabricated/dangling/malformed/duplicate markers, unrendered
claim markers, ungrounded key findings, unknown claim labels, status changed
after rendering, citation attached to the wrong claim, inconsistent
confidence, echoed instructions, unregistered URLs, credentials and a missing
deterministic label blocks; overclaiming and deleted sources warn);
`tests/db/test_research_db.py::test_a_broken_citation_link_blocks_citation_validation`;
`tests/db/test_research_api_db.py::test_exports_refuse_a_report_that_failed_validation`.

## 8. Secrets and redaction

- Secrets come only from the environment (`SecretStr` in settings); none are
  exposed through `VITE_*` variables (the browser only gets the Clerk
  *publishable* key and the API origin).
- `redact()` masks private keys, bearer tokens, JWTs, provider keys
  (Anthropic, OpenAI, Stripe-style, GitHub, AWS, Slack, Google, NVIDIA),
  credentials in URLs and `key=value` pairs with sensitive names. It is
  applied to every log line (message, extras, tracebacks), every research
  event payload (and so every SSE frame) and production-config refusal
  messages. Diagnostics additionally mask e-mail addresses.
- API errors never echo input values, exception text, paths or stack traces.
- The report guardrail `redaction_clean` blocks a report containing a
  credential-shaped string.
- `/api/system/status` exposes states and counts only — never keys, URLs or
  worker identities (tested).
- `scripts/scan-secrets.sh` runs before every push and in CI.

Limitation: redaction is pattern-based and can miss secrets in unknown
formats; code must still avoid logging secrets in the first place.

## 9. Resource limits

Mode budgets (snapshotted per task, under hard caps) bound plan steps and
revisions, tool calls, model calls, follow-ups, sources, evidence, claims
verified, runtime and report length; each has a test that hits it and checks
the stop reason, exposed as a stable termination code (`TOOL_LIMIT`,
`SOURCE_LIMIT`, `EVIDENCE_LIMIT`, `FOLLOWUP_LIMIT`, `MODEL_CALL_LIMIT`,
`RUNTIME_LIMIT`, `REPORT_LIMIT`, …). Per user: 20 tasks/hour and 3 active
tasks, enforced under a per-workspace advisory lock so concurrent requests
cannot exceed them (tested with concurrent creates); 300 requests/minute per
API instance.

## 10. Frontend

Report Markdown is rendered with `rehype-sanitize` (no raw HTML, scripts,
event handlers or `javascript:` URLs — tested); links open with
`rel="noopener noreferrer"`; every response is validated with Zod; switching
tasks aborts the previous task's requests (tested). `localStorage` holds UI
preferences only (theme, sidebar) — never tokens, identities or research data
(`frontend/src/lib/storage.ts`); Clerk manages its own session storage.
