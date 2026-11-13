"""Tool registry and the single, validated execution path for tool calls."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime

from pydantic import ValidationError

from app.core.config import Settings
from app.tools.base import (
    READ_ONLY_CAPABILITIES,
    Tool,
    ToolContext,
    ToolError,
    ToolInput,
    ToolItem,
    ToolSpec,
    ToolStatus,
)
from app.tools.validation import validate_items

logger = logging.getLogger("orbit.tools")


@dataclass(frozen=True)
class ToolOutcome:
    tool: str
    status: ToolStatus
    items: list[ToolItem]
    duration_ms: int
    error_code: str | None = None
    rejected: list[dict[str, object]] = field(default_factory=list)  # quarantined items

    @property
    def rejected_reasons(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for entry in self.rejected:
            reason = str(entry["reason"])
            counts[reason] = counts.get(reason, 0) + 1
        return dict(sorted(counts.items()))


class ToolRegistry:
    def __init__(self, tools: Iterable[Tool]) -> None:
        self._tools: dict[str, Tool] = {}
        for tool in tools:
            if tool.spec.name in self._tools:
                raise ValueError(f"duplicate tool name {tool.spec.name!r}")
            if tool.spec.capability not in READ_ONLY_CAPABILITIES:
                # Only read-only research capabilities can ever be registered: no shell,
                # code execution, filesystem, secrets, database writes or arbitrary HTTP.
                raise ValueError(f"tool {tool.spec.name!r} has a non-allowlisted capability")
            self._tools[tool.spec.name] = tool

    def names(self) -> list[str]:
        return sorted(self._tools)

    def spec(self, name: str) -> ToolSpec | None:
        tool = self._tools.get(name)
        return tool.spec if tool else None

    def available(self, settings: Settings, *, deterministic: bool) -> list[ToolSpec]:
        return [
            tool.spec
            for name, tool in sorted(self._tools.items())
            if tool.available(settings, deterministic=deterministic)
        ]

    async def execute(
        self, name: str, raw_input: dict[str, object], context: ToolContext
    ) -> ToolOutcome:
        """Validate input, enforce the timeout, validate output. Never raises."""
        started = time.perf_counter()

        def outcome(status: ToolStatus, items: list[ToolItem], code: str | None) -> ToolOutcome:
            elapsed = int((time.perf_counter() - started) * 1000)
            return ToolOutcome(name, status, items, elapsed, code)

        tool = self._tools.get(name)
        if tool is None or not tool.available(
            context.settings, deterministic=context.deterministic
        ):
            return outcome(ToolStatus.BLOCKED, [], "tool_unavailable")
        try:
            call = ToolInput.model_validate(raw_input)
        except ValidationError:
            return outcome(ToolStatus.BLOCKED, [], "invalid_tool_input")
        call = call.model_copy(update={"max_results": min(call.max_results, tool.spec.max_results)})
        try:
            async with asyncio.timeout(tool.spec.timeout_seconds):
                items = await tool.run(call, context)
        except TimeoutError:
            return outcome(ToolStatus.TIMEOUT, [], "timeout")
        except ToolError as exc:
            return outcome(exc.status, [], exc.code)
        except Exception as exc:  # adapter bug or unexpected upstream failure
            logger.warning("tool failed", extra={"tool": name, "error_type": type(exc).__name__})
            return outcome(ToolStatus.ERROR, [], "tool_failed")
        checked = validate_items(
            list(items)[: call.max_results], tool.spec, today=datetime.now(UTC).date()
        )
        if checked.rejected:
            logger.info(
                "tool output quarantined",
                extra={"tool": name, "rejected": len(checked.rejected), **checked.reasons},
            )
        result = outcome(ToolStatus.OK, checked.accepted, None)
        result.rejected.extend(checked.rejected)
        return result
