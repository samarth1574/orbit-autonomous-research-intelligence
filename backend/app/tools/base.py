"""Research tool contract (docs/research-engine.md §8).

Only registered tools exist; there is no generic "call anything" tool and
never shell, code execution, filesystem, raw SQL or non-GET HTTP. Every tool
validates its input and returns `ToolItem`s; anything that fails validation
becomes a tool error and never evidence. Retrieved text is untrusted data.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from typing import Any, Literal, Protocol, runtime_checkable

import httpx
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.principal import WorkspaceScope
from app.core.config import Settings

MAX_SNIPPET_CHARS = 2000


class ToolCapability(StrEnum):
    """Every capability a research tool can have. All of them are read-only."""

    WEB_SEARCH = "web_search"
    ACADEMIC_SEARCH = "academic_search"
    URL_FETCH = "url_fetch"  # GET only, SSRF-guarded (URL_EXTRACTION)
    KB_RETRIEVAL = "kb_retrieval"  # workspace knowledge search (KNOWLEDGE_SEARCH)
    DOCUMENT_SEARCH = "document_search"  # selected documents (DOCUMENT_READ)


# The registry refuses any tool whose capability is not in this set. Report
# generation is not a tool: it is a graph step that only reads persisted rows.
READ_ONLY_CAPABILITIES: frozenset[ToolCapability] = frozenset(ToolCapability)


SourceKindLiteral = Literal["document", "web_page", "academic_paper"]
EvidenceTypeLiteral = Literal["quotation", "abstract", "statistic", "metadata", "document_chunk"]


class ToolInput(BaseModel):
    """Arguments for one tool call. `query` is a search query or, for
    `url_extract`, a URL that must pass the SSRF policy."""

    query: str = Field(min_length=1, max_length=300)
    max_results: int = Field(default=5, ge=1, le=20)


class ToolItem(BaseModel):
    """One retrieved item; becomes an `evidence` row (+ `sources` upsert)."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=500)
    snippet: str = Field(min_length=1, max_length=MAX_SNIPPET_CHARS)
    source_kind: SourceKindLiteral
    evidence_type: EvidenceTypeLiteral
    url: str | None = Field(default=None, max_length=2000)
    publisher: str | None = Field(default=None, max_length=300)
    authors: list[str] = Field(default_factory=list, max_length=50)
    published_at: date | None = None
    external_ids: dict[str, str] = Field(default_factory=dict)
    locator: dict[str, Any] = Field(default_factory=dict)  # page, section_path, char_start/end
    document_id: uuid.UUID | None = None
    chunk_id: uuid.UUID | None = None
    score: float | None = None
    rank: int = Field(default=0, ge=0)
    # Set when the item came from a deterministic fixture rather than the network.
    fixture: bool = False


class ToolStatus(StrEnum):
    OK = "ok"
    ERROR = "error"
    TIMEOUT = "timeout"
    BLOCKED = "blocked"


@dataclass(frozen=True)
class ToolSpec:
    name: str
    version: str
    description: str  # shown to the planner
    capability: ToolCapability
    network_access: bool
    timeout_seconds: float = 20.0
    max_results: int = 5
    cost_weight: int = 1


@dataclass
class ToolContext:
    """What a tool may use. No settings secrets are exposed beyond `settings`
    fields the adapter needs; tools never see request headers or tokens."""

    settings: Settings
    scope: WorkspaceScope
    session: AsyncSession | None = None  # for knowledge-base tools
    http: httpx.AsyncClient | None = None  # SSRF-guarded client for network tools
    document_ids: Sequence[uuid.UUID] | None = None
    deterministic: bool = False  # use fixture adapters instead of the network
    extras: dict[str, Any] = field(default_factory=dict)  # e.g. the Retriever


class ToolError(Exception):
    """Raised by a tool for an expected failure; `code` is safe to persist."""

    def __init__(self, code: str, status: ToolStatus = ToolStatus.ERROR) -> None:
        super().__init__(code)
        self.code = code
        self.status = status


@runtime_checkable
class Tool(Protocol):
    spec: ToolSpec

    def available(self, settings: Settings, *, deterministic: bool) -> bool:
        """Whether the tool can run in this configuration (keys, flags, mode)."""
        ...

    async def run(self, call: ToolInput, context: ToolContext) -> list[ToolItem]: ...
