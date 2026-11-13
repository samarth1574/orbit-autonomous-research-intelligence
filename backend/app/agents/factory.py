"""Choose roles for a run: LLM-backed when a live provider is configured."""

from __future__ import annotations

from app.agents.base import ResearchRoles
from app.agents.heuristic import HeuristicRoles
from app.agents.llm import CallCounter, LLMRoles
from app.core.config import Settings
from app.providers.base import LLMProvider
from app.providers.registry import build_llm_provider


def build_roles(
    settings: Settings, counter: CallCounter, provider: LLMProvider | None = None
) -> ResearchRoles:
    llm = provider if provider is not None else build_llm_provider(settings)
    if llm is None:
        return HeuristicRoles()
    return LLMRoles(llm, settings, counter)
