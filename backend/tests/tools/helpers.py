"""Tool test helpers. Nothing here resolves real DNS or opens sockets."""

from __future__ import annotations

import socket
from collections.abc import Callable, Coroutine
from typing import Any

import httpx

from app.auth.principal import WorkspaceScope
from app.core.config import Settings
from app.tools.base import ToolContext
from app.tools.http import DEFAULT_POLICY, FetchPolicy, GuardedAsyncClient

PUBLIC_IP = "93.184.216.34"
PUBLIC_IP_2 = "93.184.216.35"

Handler = (
    Callable[[httpx.Request], httpx.Response]
    | Callable[[httpx.Request], Coroutine[None, None, httpx.Response]]
)


class FakeResolver:
    """Injected DNS: fixed answers per host, optional per-call sequences, call log."""

    def __init__(self, answers: dict[str, list[str]] | None = None) -> None:
        self.answers: dict[str, list[str]] = {
            "public.example.org": [PUBLIC_IP],
            "other.example.org": [PUBLIC_IP_2],
            "export.arxiv.org": [PUBLIC_IP],
            "api.semanticscholar.org": [PUBLIC_IP],
            "api.search.brave.com": [PUBLIC_IP],
            "internal.example.org": ["10.0.0.7"],
            "metadata.example.org": ["169.254.169.254"],
            "mixed.example.org": [PUBLIC_IP, "127.0.0.1"],
            "v6private.example.org": ["fd00::1"],
            "mapped.example.org": ["::ffff:192.168.1.10"],
        }
        self.answers.update(answers or {})
        self.sequences: dict[str, list[list[str]]] = {}
        self.calls: list[str] = []

    def sequence(self, host: str, *answers: list[str]) -> None:
        """Successive calls for `host` return these answers in turn (DNS rebinding)."""
        self.sequences[host] = list(answers)

    async def __call__(self, host: str, port: int) -> list[str]:
        name = host.rstrip(".").lower()
        self.calls.append(name)
        queued = self.sequences.get(name)
        if queued:
            return queued.pop(0) if len(queued) > 1 else queued[0]
        if name not in self.answers:
            raise socket.gaierror(socket.EAI_NONAME, "unknown host")
        return list(self.answers[name])


def mock_client(
    handler: Handler, resolver: FakeResolver, policy: FetchPolicy = DEFAULT_POLICY
) -> GuardedAsyncClient:
    """A guarded client whose transport is an in-memory handler."""
    return GuardedAsyncClient(
        resolver=resolver, policy=policy, transport=httpx.MockTransport(handler)
    )


def make_context(
    settings: Settings,
    scope: WorkspaceScope,
    *,
    http: httpx.AsyncClient | None = None,
    deterministic: bool = False,
    **extras: Any,
) -> ToolContext:
    return ToolContext(
        settings=settings, scope=scope, http=http, deterministic=deterministic, extras=extras
    )
