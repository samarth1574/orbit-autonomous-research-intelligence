"""Request body size limit enforced while the body streams in.

FastAPI parses multipart forms (and spools them to disk) before the endpoint
runs, so a size check inside the endpoint comes too late: a huge chunked upload
would fill the temp disk first. This middleware counts bytes as they are
received and answers with the standard 413 error envelope as soon as the limit
is passed, or immediately when Content-Length already exceeds it.

The overflow is signalled with a private `BaseException`, because FastAPI
turns any `Exception` raised while parsing a form into a generic 400.
"""

from __future__ import annotations

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.errors import ErrorCode, error_response


class _BodyTooLarge(BaseException):
    """Raised from `receive` once the body exceeds the limit."""


class BodySizeLimitMiddleware:
    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        declared = dict(scope.get("headers") or []).get(b"content-length", b"")
        if declared.isdigit() and int(declared) > self.max_bytes:
            await self._reject(scope, receive, send)
            return
        received = 0
        started = False

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    raise _BodyTooLarge
            return message

        async def tracking_send(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracking_send)
        except _BodyTooLarge:
            if started:  # cannot happen: the body is read before any response
                raise
            await self._reject(scope, receive, send)

    async def _reject(self, scope: Scope, receive: Receive, send: Send) -> None:
        response = error_response(413, ErrorCode.PAYLOAD_TOO_LARGE)
        await response(scope, receive, send)
