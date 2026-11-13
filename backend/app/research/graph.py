"""The bounded research StateGraph (docs/research-engine.md §4).

Every node is wrapped so that it first checks cancellation and the hard
deadline, and so that provider failures, exhausted model budgets and
unexpected errors become a recorded stop reason instead of a crash. A halted
run skips straight to `persist_results` → `complete`, so every task ends with
a terminal status and event.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from langgraph.graph import END, START, StateGraph

from app.agents.llm import ModelBudgetExceeded
from app.providers.base import ProviderError
from app.research import nodes as N
from app.research import reporting as R
from app.research.runtime import ResearchDeps, ResearchState, load_task, now

logger = logging.getLogger("orbit.research")

NodeFn = Callable[[ResearchDeps, ResearchState], Awaitable[ResearchState]]
WRAP_UP = ("persist_results", "complete")
RECURSION_LIMIT = 300  # loop bounds come from budgets; this only guards against bugs


async def _precheck(deps: ResearchDeps, state: ResearchState) -> ResearchState | None:
    async with deps.sessionmaker() as session:
        task = await load_task(session, state)
        if task.cancel_requested_at is not None:
            return {"halt": True, "stop_reason": "cancelled"}
    if now() >= state.get("hard_deadline", float("inf")):
        return {"halt": True, "stop_reason": "runtime_exceeded", "error_code": "runtime_exceeded"}
    return None


def _guard(name: str, fn: NodeFn, deps: ResearchDeps) -> Any:
    # Returns an async node callable; typed Any because LangGraph's add_node
    # overloads do not accept a plain Callable[[TypedDict], Awaitable[...]].
    async def node(state: ResearchState) -> ResearchState:
        if name not in WRAP_UP:
            if state.get("halt"):
                return {}
            if name != "validate_input":
                halted = await _precheck(deps, state)
                if halted:
                    return halted
        try:
            return await fn(deps, state)
        except ModelBudgetExceeded:
            return {
                "halt": True,
                "stop_reason": "budget_exhausted:max_model_calls",
                "error_code": "model_budget_exhausted",
            }
        except ProviderError as exc:
            logger.warning(
                "provider unavailable", extra={"node": name, "error_type": type(exc).__name__}
            )
            return {
                "halt": True,
                "stop_reason": "provider_unavailable",
                "error_code": "provider_unavailable",
            }
        except Exception:
            logger.exception("research node failed", extra={"node": name})
            if name in WRAP_UP:
                raise
            return {"halt": True, "stop_reason": "internal_error", "error_code": "internal_error"}

    node.__name__ = name
    return node


def build_graph(deps: ResearchDeps) -> StateGraph[Any]:
    graph: StateGraph[Any] = StateGraph(ResearchState)
    steps: dict[str, NodeFn] = {
        "validate_input": N.validate_input,
        "understand_objective": N.understand_objective,
        "plan_research": N.plan_research,
        "validate_plan": N.validate_plan,
        "select_tools": N.select_tools,
        "execute_tools": N.execute_tools,
        "normalize_evidence": N.normalize_evidence,
        "extract_claims": N.extract_claims,
        "assess_coverage": N.assess_coverage,
        "analyze_gaps": N.analyze_gaps,
        "prioritize_gaps": N.prioritize_gaps,
        "followup_research": N.followup_research,
        "analyze_conflicts": N.analyze_conflicts,
        "conflict_followup": N.conflict_followup,
        "verify_claims": N.verify_claims,
        "build_provenance": R.build_provenance,
        "validate_citations": R.validate_citations,
        "synthesize_report": R.synthesize_report,
        "validate_guardrails": R.validate_guardrails,
        "persist_results": R.persist_results,
        "complete": R.complete,
    }
    for name, fn in steps.items():
        graph.add_node(name, _guard(name, fn, deps))

    def then(source: str, target: str) -> None:
        graph.add_conditional_edges(
            source,
            lambda s: "persist_results" if s.get("halt") else target,
            [target, "persist_results"],
        )

    graph.add_edge(START, "validate_input")
    then("validate_input", "understand_objective")
    then("understand_objective", "plan_research")
    then("plan_research", "validate_plan")
    graph.add_conditional_edges(
        "validate_plan",
        lambda s: (
            "persist_results"
            if s.get("halt")
            else ("plan_research" if s.get("revision_reason") else "select_tools")
        ),
        ["plan_research", "select_tools", "persist_results"],
    )
    for a, b in [
        ("select_tools", "execute_tools"),
        ("execute_tools", "normalize_evidence"),
        ("normalize_evidence", "extract_claims"),
        ("extract_claims", "assess_coverage"),
        ("assess_coverage", "analyze_gaps"),
        ("analyze_gaps", "prioritize_gaps"),
    ]:
        then(a, b)

    async def after_gaps(state: ResearchState) -> str:
        return "persist_results" if state.get("halt") else await N.research_router(deps, state)

    graph.add_conditional_edges(
        "prioritize_gaps", after_gaps, ["followup_research", "analyze_conflicts", "persist_results"]
    )
    graph.add_conditional_edges(
        "followup_research",
        lambda s: "persist_results" if s.get("halt") else N.followup_router(s),
        ["select_tools", "analyze_conflicts", "persist_results"],
    )

    async def after_conflicts(state: ResearchState) -> str:
        return "persist_results" if state.get("halt") else await N.conflict_router(deps, state)

    graph.add_conditional_edges(
        "analyze_conflicts",
        after_conflicts,
        ["conflict_followup", "verify_claims", "persist_results"],
    )
    then("conflict_followup", "followup_research")
    for a, b in [
        ("verify_claims", "build_provenance"),
        ("build_provenance", "validate_citations"),
        ("validate_citations", "synthesize_report"),
        ("synthesize_report", "validate_guardrails"),
    ]:
        then(a, b)
    graph.add_conditional_edges(
        "validate_guardrails",
        lambda s: "persist_results" if s.get("halt") else R.guardrail_router(s),
        ["synthesize_report", "persist_results"],
    )
    graph.add_edge("persist_results", "complete")
    graph.add_edge("complete", END)
    return graph
