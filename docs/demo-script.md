# ORBIT — 4-minute demo script

A reproducible walkthrough on the local stack in **deterministic mode** (no
paid API keys). Everything shown is real system behaviour — retrieval,
budgets, verification rules, provenance, citation validation and guardrails —
but the prose and fixture sources are synthetic and the UI says so. Say that
up front.

## Before the demo (once, ~5 minutes)

Start the stack as in the [README](../README.md#run-it-locally) with local
embeddings (`EMBEDDING_PROVIDER=local`), then upload the four sample documents
so the knowledge base is not empty:

```bash
for f in ai-manufacturing-jobs ai-healthcare-diagnostics ai-education-teachers it-services-genai; do
  curl -s -H "X-Dev-User: dev-alice" \
    -F "file=@evals/datasets/retrieval/v1/corpus/$f.md" \
    http://localhost:8000/api/documents > /dev/null
done
```

Open http://localhost:5173 (if another local app already owns `localhost:5173`,
use `http://127.0.0.1:5173` and add it to `CORS_ALLOWED_ORIGINS`).

## The demo

**0:00 — The problem (20 s).** "Classic RAG retrieves text and writes an
answer you have to trust. ORBIT plans research, gathers evidence from several
source types, verifies claims, finds conflicts and produces a report where
every statement traces back to its source — and refuses to publish a report
that fails validation."

**0:20 — Sources (20 s).** Open **Sources**: four documents, status *Ready*,
with chunk counts. "Uploads are type-sniffed, chunked by page and section and
embedded locally with bge-small; retrieval is hybrid — pgvector plus
PostgreSQL full-text, fused with reciprocal rank fusion, then reranked."

**0:40 — Start research (30 s).** **New research** → objective:
_"Analyse the impact of artificial intelligence on employment in India across
manufacturing, healthcare, education and IT services."_ Show the three mode
cards and point out the budgets come from the server
(`GET /api/research/modes`). Choose **Standard**, keep Web, Academic and Your
documents on, **Start research**.

**1:10 — Live timeline (30 s).** The workspace opens immediately; the status
shows the current phase (planning → researching → analysing → verifying →
synthesizing → validating). Open **Timeline**: plan created, tool calls with
result counts, evidence added, claims extracted, follow-up rounds, conflicts,
verification, report generated, report validated. "This stream is replayed
from persisted events — refresh the page and nothing restarts."
Refresh the browser to prove it.

**1:40 — Plan and evidence (30 s).** **Plan**: sub-questions and steps, each
bound to an allowlisted tool. **Evidence**: open one item — snippet, source,
page or URL, the step that retrieved it, and any injection flag.

**2:10 — Claims, verification, conflicts (40 s).** **Claims**: statuses
(verified, partially supported, contradicted, insufficient evidence). Open a
claim: supporting and refuting evidence, confidence decomposition, the
report sections that state it. **Conflicts**: each pair with its type
(numeric, semantic, temporal, scope), resolution and the evidence on both
sides. "Scope and period are compared before values, so figures for
different years or regions are never called a contradiction — that rule has
its own test."

**2:50 — Report (40 s).** **Report**: badges *Citations validated* and
*Validation: valid*, the citation-integrity counters (total / valid / invalid
/ orphan / unsupported). Point at a key finding: "**Verified:** …" — "that
qualifier is rendered by the backend from the verification rules; the
narrator can't upgrade it." Click a citation number → the drawer resolves
citation → evidence → source. Scroll to **Guardrail checks** — every check
with its stage and result.

**3:30 — Provenance and export (20 s).** **Provenance**: focus a claim and
walk objective → step → source → evidence → claim → verification → report
section. **Export → JSON**: the persisted report plus the validation result.

**3:50 — Close (10 s).** **Settings → Research engine**: worker online,
database and checkpoints OK, guardrail version, deterministic mode clearly
labelled. "Same pipeline with a model key: Anthropic or OpenAI roles replace
the rule-based ones, everything else is identical."

## If asked "does it really block bad reports?"

Show the tests, not slides:

```bash
cd backend && uv run pytest tests/db/test_guardrails_db.py -q
```

Each case tampers with a real report (fabricated citation, unrendered claim
marker, status changed after rendering, citation on the wrong claim, echoed
instructions, credential in text, …) and asserts it is blocked; exports of a
blocked report return 409.
