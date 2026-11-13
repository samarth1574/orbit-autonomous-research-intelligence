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
