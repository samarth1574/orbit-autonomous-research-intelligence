# ORBIT — Final engineering audit (Phase 13)

_Audit date 2026-11-13/14. Release candidate: `main` after the commits listed
below. Results of the final gate run: [`release/final-quality-report.json`](../release/final-quality-report.json)._

## 1. Scope and method

The audit covered the **whole codebase**, not only the Phase 11–12 changes:
every API route and service, the research graph and its nodes, the
validation pipeline, the worker and queue, SSE streaming, ingestion and
retrieval, the provider and tool layers, authentication, configuration,
migrations, the evaluation framework, the frontend renderers and API client,
and the documentation's claims.

1. **Independent read-only review.** A separate reviewer, not involved in
   writing the Phase 11–12 code and given the code rather than conclusions,
   traced request → auth → workspace → task → planner → tools → RAG →
   evidence → claims → gaps → follow-up → conflicts → verification →
   provenance → citations → guardrails → report → persistence → export, and
   checked security, integrity, robustness, metric honesty, dead code and
   every doc claim. It ran ruff, mypy, the non-database tests and the database
   tests (against a separate test database), and wrote pure-function
   reproductions for the defects it could reproduce.
2. **Verification and fixes.** Every finding was re-checked in code; each
   confirmed defect was fixed with a regression test that fails without the fix
   where that was practical (e.g. the cancellation test fails with
   `internal_error` on the pre-fix code because the cancel hits a row lock).
   The reviewer's reproductions were re-run against the fixes.
3. **Gates.** All mandatory gates were re-run locally and in CI on the
   release commit (§5).

## 2. Result

| Severity | Found | Fixed | Open |
|---|---|---|---|
| Critical | 0 | — | 0 |
| High | 5 | 5 | 0 |
| Medium | 12 | 11 fully, 1 mitigated (M12) | 0 unmitigated |
| Low | 9 | 9 | 0 |
| False doc claims | 21 | 21 corrected | 0 |

**Zero known critical or high-severity defects remain.** Areas found sound,
with what was checked: workspace scoping on every route (composite FKs,
identical 404s; 100 database tests), dev-identity gating, JWT verification
(RS256, `kid`, `exp`/`iat`/`iss`/`sub`/`azp`), SSRF (schemes, ports, userinfo,
legacy and embedded IP forms, connect-time pinning, per-hop revalidation,
decompression caps, GET only), file paths (IDs only), no shell or code
execution, frontend rendering (`skipHtml` + sanitize, no
`dangerouslySetInnerHTML`, same-origin redirects), CORS (explicit origins,
`*` refused in production), no secrets in status/events/exports/eval output,
export gating, bounded graph loops, SSE ordering, migrations without drift,
and evaluation gates that compare computed values to thresholds and never
report SKIPPED as PASS.

## 3. Findings and resolution

Fix commits: `728f08b` (high + M3, M8, L8), `930044c` (medium + low), and the
documentation commit that follows this audit.

### High

| ID | Defect | Fix | Proving test |
|---|---|---|---|
| H1 | A lost job lease (DB blip, blocked loop) let a second worker run the same job while the first kept going | Renewal survives transient errors; a lost lease cancels the local run; finishing requires holding a `running` job | `test_a_lost_lease_stops_the_local_run`, `test_a_transient_renewal_error_does_not_stop_the_job` |
| H2 | A narrator could write its own "**Verified:**" next to an unverified claim, and cited lines without a claim were never checked; the report still validated | Model-written status labels and limitation notes are stripped before rendering; new critical checks `status_language_authoritative` and `cited_statements_grounded` | `test_status_labels_written_by_the_model_are_replaced_by_the_rendered_one`, `test_unrendered_status_language_and_ungrounded_citations_block` |
| H3 | Trimming detailed findings to fit the word budget left claim references pointing at the wrong lines, so valid reports were blocked | Dropped lines remove their references and the rest are re-indexed | `test_trimming_reindexes_or_drops_claim_references`, `test_fit_to_budget_reports_the_lines_it_dropped`, `test_trimming_detailed_findings_keeps_the_report_valid` |
| H4 | Long nodes held the task row lock across tool and model calls, so a cancel hung for minutes and repeated cancels could exhaust the API pool | Long nodes commit before every external call; cancellation and the deadline are checked before each tool call and claim verification | `test_cancellation_during_a_tool_call_is_not_blocked_and_stops_the_run` (fails on the pre-fix code) |
| H5 | Cancel could overwrite a concurrently committed `completed` with `cancelling`, leaving the task stuck and counting toward the active-task limit | Cancel locks and re-reads the row (`FOR UPDATE`) | `test_cancel_never_overwrites_a_status_committed_meanwhile` |

### Medium

| ID | Defect | Resolution | Test |
|---|---|---|---|
| M1 | Upload size checked only after the body was spooled to disk | Body limit enforced while streaming (ASGI middleware) | `test_oversized_bodies_are_refused_while_streaming`, `test_body_limit_rejects_a_declared_oversized_body_before_reading` |
| M2 | Unbounded SSE streams, each holding a LISTEN connection | 5 per user per instance; 429 `too_many_streams` | `test_open_streams_are_capped_per_user_and_released_on_close` |
| M3 | Non-numeric claim periods crashed verification | Year parsed from free text | `test_free_text_periods_never_crash_recency` |
| M4 | Claim text reached the verifier outside an escaped block | `<claim>` block, escaped, declared untrusted | `test_the_verifier_sees_the_claim_as_escaped_untrusted_data` |
| M5 | Ingestion parsing blocked the worker event loop | Parsing and chunking in a worker thread | covered by the ingestion tests (non-blocking not separately asserted) |
| M6 | Documents could stay `processing` forever | Unexpected parser errors → `parse_failed`; exhausted jobs fail their document | `test_an_unexpected_parser_error_fails_the_document_safely` |
| M7 | Schema repairs and retries were not counted as model calls | Repairs count against `max_model_calls`; transient retries (≤ 3, bounded by the retry policy) are not counted — documented | `test_a_schema_repair_counts_as_a_model_call` |
| M8 | Runtime and cancellation checked only at node entry; a retry reset the deadline | Checks before each tool call and verification; deadlines from the persisted start | `test_cancellation_during_a_tool_call_is_not_blocked_and_stops_the_run` |
| M9 | Duplicate evidence labels could satisfy the derived-claim rule and break the link key | Labels de-duplicated | live-path only; covered by code review |
| M10 | Two low-quality outlets could verify a claim; verifier quotes were stored unchecked | Only sources of quality ≥ 0.5 count as independent; quotes kept only if verbatim | `test_low_quality_sources_do_not_count_as_independent` |
| M11 | During a JWKS outage every request made its own 5 s fetch behind a lock | Refreshes rate limited while stale; cached keys keep working | `test_stale_keys_keep_working_during_an_outage_with_one_fetch_per_interval` |
| M12 | Production safety fails open when `APP_ENV` is omitted | **Mitigated:** the container image defaults to `APP_ENV=production` and fails closed; the API logs a warning when `APP_ENV` is unset. A non-container deployment must still set it (documented in `docs/deployment.md`) | startup warning; image default |

### Low

L1 evaluation summary collisions and hard-coded live status, and the Trust
page's unreadable metric table (fixed; `TrustPage.test.tsx`,
`test_eval_suites_db.py`); L2 retrieval-v2 recorded `passed` without
thresholds (now `skipped`); L3 non-ASCII digits in `Last-Event-ID` caused a 500
(tested); L4 frontend/backend dev-identity patterns differed (tested); L5 the
`POSTGRES_PASSWORD` placeholder blocked `DATABASE_URL`-only production configs
(tested); L6 credentials could be resent after an https → http redirect
(tested); L7 checkpoints were never deleted (deleted when a run finishes;
asserted in the recovery test); L8 a cancelled job could be re-queued by a
failing worker (guarded on `running`); L9 long SSE replays paused between
batches (no pause between full batches).

### Documentation corrected

Report-status forgery and verifier-prompt claims (now true), "narrative
sections are never trimmed", SSE stream limit (now implemented, per instance),
cancellation granularity, cancel event, guardrail count (21 checks, not nine),
"independence and quality" (now true), upload limits (streaming now true;
extension agreement, DOCX/PDF limits and timeout corrected to the code),
response cap (2 MB), unknown request fields (ignored, not rejected),
composite-FK coverage (jobs and checkpoints are exceptions), logging contents,
evaluation tie-breaking and paraphrase numbers, stale known-limitations
entries, the CI status and the node count (21).

## 4. Defects found before the audit (Phase 11–12, for completeness)

Found by the evaluation suites, the E2E run and testing, and fixed with tests:
the repair attempt erasing every valid citation; Quick reports exceeding
their word budget; unverified claims blocking validation; weak injection
detection (2/11 → 11/11); random keyword tie-breaking; conflict detection
(3/9 → 7/9, false genuine 3/5 → 0/5); jobs that crash their worker looping
forever; the worker dying on a database outage; multi-paragraph claims from
uploaded Markdown; dev identity reset on reload; focus loss in the citation
drawer; overflow at narrow widths; underscore stripping in Markdown parsing;
JSON-quoted keys escaping redaction.

## 5. Final verification

Every gate below was run at commit `df3d16d` (clean tree; the release commit only adds this report) and is recorded with its
command, exit code and output summary in
[`release/final-quality-report.json`](../release/final-quality-report.json)
(written by `scripts/quality_report.py`, not by hand). CI runs the same gates
plus the container build, Compose smoke test and gitleaks on every push.

| Gate | Result |
|---|---|
| Secrets scan (repository) and gitleaks (CI, full history) | clean |
| ruff, ruff format, mypy strict | clean |
| Backend tests incl. PostgreSQL | 741 passed; 8 opt-in live/local-model tests skipped with reasons; all 111 PostgreSQL tests ran (none skipped) |
| Evaluation suites (`python -m evals run`) | retrieval-v1, retrieval-v2, security-v1, research-v1 PASS (217 cases, 0 mandatory failures; 13 advisory hard cases reported as FAIL by design); live SKIPPED (no key) |
| Frontend typecheck, lint, tests, build | clean; 94 tests passed |
| Playwright E2E against a real deterministic stack | 28 passed (`scripts/e2e-stack.sh run`) |
| Containers + Compose smoke test | CI only (no Docker locally); green in CI |

## 6. What remains, honestly

Not defects but unverified because credentials or infrastructure are
unavailable: live LLM research and the live evaluation suite, real Clerk
sign-in with two live identities, the Brave and keyless Semantic Scholar APIs
against the real services, and a cloud deployment. Design limitations
(pattern-based injection signals and redaction, structural rather than
semantic verification alignment, small synthetic evaluation corpora,
per-instance rate limits) are listed in
[known-limitations.md](known-limitations.md). Feature development is frozen
at this commit.
