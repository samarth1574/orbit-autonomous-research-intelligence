"""Structured JSON logging with redaction.

Every record becomes one JSON object per line with a UTC timestamp, level,
logger, message, the current request ID and any `extra` fields. The message,
extra fields and formatted exceptions all pass through `redact`.
"""

from __future__ import annotations

import json
import logging
import sys
from datetime import UTC, datetime
from typing import Any

from app.core.context import current_request_id
from app.core.redaction import redact_diagnostics

# Attributes every LogRecord has; anything else came from `extra=`.
_STANDARD_ATTRS = frozenset(vars(logging.makeLogRecord({})).keys()) | {"message", "asctime"}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, tz=UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_diagnostics(record.getMessage()),
        }
        request_id = current_request_id()
        if request_id:
            payload["request_id"] = request_id
        for key, value in vars(record).items():
            if key not in _STANDARD_ATTRS and not key.startswith("_"):
                payload[key] = redact_diagnostics(value)
        if record.exc_info:
            payload["exc_type"] = record.exc_info[0].__name__ if record.exc_info[0] else None
            payload["exc"] = redact_diagnostics(self.formatException(record.exc_info))
        return json.dumps(payload, default=str, ensure_ascii=False)


class _StdoutJsonHandler(logging.Handler):
    """Writes formatted records to the *current* `sys.stdout`.

    Looking stdout up at emit time (instead of binding it once) keeps logging
    correct when stdout is redirected later, e.g. by process managers or tests.
    """

    def emit(self, record: logging.LogRecord) -> None:
        try:
            sys.stdout.write(self.format(record) + "\n")
            sys.stdout.flush()
        except Exception:
            self.handleError(record)


def configure_logging(level: str = "INFO") -> None:
    """Install the JSON handler on the root logger (idempotent)."""
    root = logging.getLogger()
    for existing in list(root.handlers):
        if isinstance(existing, _StdoutJsonHandler):
            root.removeHandler(existing)
    handler = _StdoutJsonHandler()
    handler.setFormatter(JsonFormatter())
    root.addHandler(handler)
    root.setLevel(level)
    # Uvicorn's own access log would duplicate ours and includes query strings.
    logging.getLogger("uvicorn.access").disabled = True
