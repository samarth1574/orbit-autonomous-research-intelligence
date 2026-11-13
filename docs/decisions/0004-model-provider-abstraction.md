# 0004 — Model provider abstraction with a deterministic provider

- **Status:** Accepted
- **Date:** 2026-11-13

## Context

ORBIT must not be tied to one hardcoded model. It must support Anthropic,
OpenAI, OpenAI-compatible endpoints and an offline deterministic provider, let
each role (planner, synthesis, verification, embedding, reranking) use a
different model, and never present stub output as a real model answer.
Providers differ in features: structured output, tool calling, embeddings,
context length.

## Decision

- One interface in `backend/app/providers/`, used by all research code:
  - `LLMProvider`: `generate_text(...)` and
    `generate_structured(schema, ...)` returning a validated Pydantic object;
  - `EmbeddingProvider`: `embed(texts) -> vectors` with declared dimensions;
  - `Reranker`: `rerank(query, passages) -> scores` (optional, behind
    `RERANKER_ENABLED`).
- **Capability flags** per provider/model (for example
  `native_structured_output`, `embeddings`, `max_context_tokens`). Callers
  check capabilities instead of assuming them; unsupported combinations fail
  at startup configuration validation.
- **Per-role configuration:** `PLANNER_MODEL`, `SYNTHESIS_MODEL` and
  `VERIFICATION_MODEL` fall back to `LLM_MODEL`; embeddings use
  `EMBEDDING_PROVIDER` / `EMBEDDING_MODEL` / `EMBEDDING_DIMENSIONS`.
- **Adapters:** `anthropic` and `openai` use the official SDKs;
  `openai_compatible` uses the OpenAI SDK with `LLM_BASE_URL` and is enabled
  for a given service (for example NVIDIA NIM) only after its compatibility is
  verified by the provider test suite; `deterministic` returns reproducible
  fixture-style output derived from the input.
- **Structured output:** responses are parsed into the requested schema; on
  validation failure there is a bounded repair retry, then an explicit error.
- **Labelling:** deterministic output is tagged in every artifact, and tasks,
  reports and evaluations record `generation_mode` (`live` or
  `deterministic`).
- **Failure policy:** timeouts, retries with backoff for transient errors,
  and a typed error taxonomy. A missing or failing provider produces an
  explicit error and preserved task state — never silent success, and never
  "verified" claims.
- Provider SDK imports are confined to `providers/`.

## Consequences

Positive:

- The research graph is testable offline and deterministic in CI.
- Models can be swapped or mixed per role after benchmarking, without
  touching graph logic.
- Honest demos: deterministic runs are visibly labelled.

Negative:

- We maintain adapter code and must track SDK changes.
- The lowest common denominator matters: features only some providers have
  (for example extended thinking) need capability-gated code paths.
- Deterministic output exercises the pipeline, not model quality; quality
  claims require live evaluations (Phase 11).

## Alternatives considered

- **LangChain model wrappers throughout the codebase:** broad provider
  coverage, but leaks a large abstraction into every module and makes
  structured-output behaviour harder to control and test. LangGraph is used
  for orchestration only.
- **Single hardcoded provider:** simplest, but violates the brief and blocks
  offline tests.
- **LiteLLM proxy or library:** convenient routing, but adds a dependency
  whose feature mapping we would still need to verify per provider; our
  interface is small enough to own.

## Implementation notes (Phase 5, 2026-11-13)

- **Code:** `backend/app/providers/` — `base.py` (contracts), `registry.py`
  (factories, per-role model resolution), `anthropic_provider.py`,
  `openai_provider.py` (OpenAI and OpenAI-compatible), `embeddings.py`,
  `rerankers.py`, `retry.py`, `structured.py` (shared validate → one repair →
  `StructuredOutputError` loop), `scripted.py` (test double).
- **Structured output:** Anthropic uses JSON-schema output
  (`output_config.format`); OpenAI uses strict JSON-schema response format;
  OpenAI-compatible endpoints fall back to schema-in-prompt + validation unless
  `supports_json_schema` is verified. All paths validate with pydantic and make
  at most one repair attempt.
- **Retries:** our policy only (SDK retries disabled): exponential backoff
  with full jitter, `LLM_MAX_RETRIES`, retryable errors only. Error messages
  carry provider, status and request id — never keys or response bodies.
- **Defaults:** Anthropic roles default to `claude-opus-5-5` (overridable per
  role); the deterministic mode remains the default `LLM_PROVIDER`. The
  default model is a starting point, not a benchmark result — the Phase 11
  live evaluation compares candidates on structure, grounding, latency and cost.
- **Embeddings:** deterministic feature hashing (BLAKE2b, stable across
  processes), local fastembed (`BAAI/bge-small-en-v1.5`, 384 dims), OpenAI /
  compatible (`dimensions` passed through). **Rerankers:** BM25 (deterministic)
  and a local MiniLM cross-encoder.
- **Live tests** use dedicated `ORBIT_LIVE_*` variables so an exported
  provider key never triggers billed calls by accident; without them they are
  reported SKIPPED.
