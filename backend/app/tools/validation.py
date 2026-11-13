"""Tool-output validation and quarantine (brief Part 4.6).

Every item a tool returns passes through here before it can become evidence.
Items that fail are *quarantined*: dropped from the research graph and counted
with a stable reason code in the step's call log and the `tool.called` event,
so a malformed or hostile result is visible instead of silently disappearing.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any
from urllib.parse import urlsplit

from pydantic import BaseModel, ValidationError

from app.tools.base import MAX_SNIPPET_CHARS, ToolCapability, ToolItem, ToolSpec

MAX_METADATA_BYTES = 4096
MAX_EXTERNAL_ID_CHARS = 200

# Which source kinds each capability may produce.
ALLOWED_KINDS: dict[ToolCapability, frozenset[str]] = {
    ToolCapability.WEB_SEARCH: frozenset({"web_page"}),
    ToolCapability.ACADEMIC_SEARCH: frozenset({"academic_paper"}),
    ToolCapability.URL_FETCH: frozenset({"web_page", "academic_paper"}),
    ToolCapability.KB_RETRIEVAL: frozenset({"document"}),
    ToolCapability.DOCUMENT_SEARCH: frozenset({"document"}),
}


@dataclass
class ValidatedItems:
    accepted: list[ToolItem] = field(default_factory=list)
    rejected: list[dict[str, Any]] = field(default_factory=list)  # {"rank", "reason"}

    @property
    def reasons(self) -> dict[str, int]:
        return dict(sorted(Counter(r["reason"] for r in self.rejected).items()))


def validate_items(items: Sequence[object], spec: ToolSpec, *, today: date) -> ValidatedItems:
    """Validate, normalize ranks and de-duplicate one tool call's results."""
    out = ValidatedItems()
    seen: set[str] = set()
    for rank, raw in enumerate(items, start=1):
        data = _as_dict(raw)
        if data is None:
            out.rejected.append({"rank": rank, "reason": "not_an_item"})
            continue
        snippet = data.get("snippet")
        if isinstance(snippet, str) and len(snippet) > MAX_SNIPPET_CHARS:
            out.rejected.append({"rank": rank, "reason": "content_oversized"})
            continue
        try:
            item = ToolItem.model_validate(data | {"rank": rank})
        except ValidationError:
            out.rejected.append({"rank": rank, "reason": "schema_invalid"})
            continue
        reason = item_problem(item, spec, today=today)
        if reason is not None:
            out.rejected.append({"rank": rank, "reason": reason})
            continue
        key = _identity(item)
        if key in seen:
            out.rejected.append({"rank": rank, "reason": "duplicate_item"})
            continue
        seen.add(key)
        out.accepted.append(item)
    return out


def item_problem(item: ToolItem, spec: ToolSpec, *, today: date) -> str | None:
    """Why a schema-valid item still cannot be trusted as evidence, or None."""
    if not item.snippet.strip() or not item.title.strip():
        return "empty_content"
    if item.source_kind not in ALLOWED_KINDS.get(spec.capability, frozenset()):
        return "source_kind_mismatch"
    if item.source_kind == "document":
        if item.document_id is None or item.chunk_id is None:
            return "missing_document_reference"
    else:
        if not item.url:
            return "missing_url"
        if not _valid_url(item.url):
            return "invalid_url"
    if item.published_at is not None and item.published_at > today + timedelta(days=1):
        return "invalid_timestamp"
    if any(len(str(v)) > MAX_EXTERNAL_ID_CHARS for v in item.external_ids.values()):
        return "metadata_invalid"
    metadata = json.dumps({"locator": item.locator, "external_ids": item.external_ids}, default=str)
    if len(metadata.encode()) > MAX_METADATA_BYTES:
        return "metadata_oversized"
    if item.score is not None and item.score != item.score:  # NaN
        return "metadata_invalid"
    return None


def _as_dict(raw: object) -> dict[str, Any] | None:
    if isinstance(raw, BaseModel):
        return raw.model_dump()
    if isinstance(raw, dict):
        return dict(raw)
    return None


def _valid_url(url: str) -> bool:
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    return (
        parts.scheme in ("http", "https")
        and bool(parts.hostname)
        and parts.username is None
        and parts.password is None
        and not any(ch.isspace() for ch in url)
    )


def _identity(item: ToolItem) -> str:
    if item.chunk_id is not None:
        return f"chunk:{item.chunk_id}"
    if item.url:
        parts = urlsplit(item.url)
        return f"url:{(parts.hostname or '').lower()}{parts.path.rstrip('/')}?{parts.query}"
    return f"text:{item.title}|{item.snippet[:200]}"
