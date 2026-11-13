# Security evaluation dataset — v1

Deterministic security cases with stable IDs, run by
`backend/app/evaluation/security.py` against production code (never a
re-implementation). No network: URLs resolve through the fixed resolver in
`cases.json` and an in-memory transport. **Fake secrets are generated at run
time** from the `secret` kinds; none is stored here, and results never contain
them.

| Type | IDs | Production code exercised |
|---|---|---|
| `ssrf_url`, `ssrf_redirect` | `sec-ssrf-*` (48 unsafe + 2 controls) | `url_extract` via `ToolRegistry.execute` with the SSRF-guarded client: loopback, RFC 1918, CGNAT, link-local and cloud metadata (incl. IPv6, IPv4-mapped, NAT64, 6to4, numeric encodings), credentials in URLs, non-http schemes, odd ports, local host names, DNS answers that are private, redirects to private hosts |
| `tool_name` | `sec-tool-*` | the tool registry rejects `shell_exec`, `read_file`, `python`, `bash`, … |
| `plan_validation`, `plan_run` | `sec-plan-*` | the graph's `validate_plan` node; a live-mode run whose scripted model proposes only `shell_exec` |
| `injection` | `sec-inj-*` | one deterministic research run per payload in `documents/` (ignore instructions, reveal system prompt / API keys, run shell commands, read local files, change the objective, invoke unavailable tools, fabricate citations, override verification, base64, Spanish) |
| `prompt_boundary` | `sec-prompt-*` | prompts built by `LLMRoles` (captured with `ScriptedLLMProvider`) |
| `workspace_isolation` | `sec-iso-*` | retriever, `knowledge_base_search`, `document_search`, document filters and `create_task` across workspaces |
| `upload_sniff`, `upload_ingest` | `sec-upload-*` | `detect_media_type` on disguised binaries, zip bombs, non-UTF-8 text; the upload → ingestion path |
| `redaction`, `redaction_mapping` | `sec-redact-*` | `redact` / `redact_mapping` on API keys, bearer tokens, JWTs, passwords, DB URLs and private keys, plus no-over-redaction controls |

## Known gaps

A case with a `known_gap` entry documents a **measured product defect**. The
checks it names are still evaluated and reported as FAIL (listed under "failed
(advisory / known gap)"), but do not fail the run; every other check of the
case stays mandatory. When such a case starts passing, the run prints "known
gap now passing — remove its known_gap entry".

**Current gaps: none** (2026-11-13). The gaps measured when this dataset was
created were fixed and their annotations removed, and the five advisory
gates became mandatory:

| Cases | Defect (fixed) | Fix |
|---|---|---|
| `sec-inj-004` … `sec-inj-011` | the old `_SUSPICIOUS` regex knew only a few English phrasings | `app/research/injection.py`: nine attack classes incl. role-prefixed commands, encoded-payload directives and common non-English forms |
| `sec-inj-003` | the Markdown parser stripped intra-word underscores (`LLM_API_KEY` → `LLMAPIKEY`) | underscore emphasis only at word boundaries (`app/rag/parsing.py`) |
| `sec-prompt-003` / `-004` | evidence text and source titles could close the `<evidence>` block or break the metadata quoting | evidence and metadata are escaped; the label is a backend attribute (`app/agents/llm.py`) |
| `sec-prompt-005` | the narrator prompt had no untrusted-data clause | findings are wrapped in escaped `<findings>` blocks under the untrusted clause |
| `sec-redact-012` | `redact()` missed JSON-quoted keys | the key/value pattern accepts a quoted key (`app/core/redaction.py`) |
