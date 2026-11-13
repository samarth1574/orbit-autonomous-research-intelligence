"""Best-effort secret redaction for logs and error output.

This is a safety net, not a guarantee: it recognises common credential formats
(see `docs/security-model.md` and `docs/known-limitations.md`). Code must still
avoid logging secrets in the first place.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

REDACTED = "[REDACTED]"

_SENSITIVE_KEY = re.compile(
    r"(pass(word)?|secret|token|api[_-]?key|authorization|cookie|credential|private[_-]?key)",
    re.IGNORECASE,
)

# Order matters: specific token formats first, generic patterns last.
_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?-----END [A-Z0-9 ]*PRIVATE KEY-----", re.S
        ),
        REDACTED,
    ),
    (re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/=-]{8,}"), r"\1 " + REDACTED),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"), REDACTED),
    (re.compile(r"\bsk-ant-[A-Za-z0-9_-]{16,}"), REDACTED),
    (re.compile(r"\bsk-(?:proj-|svcacct-|admin-)?[A-Za-z0-9_-]{20,}"), REDACTED),
    (re.compile(r"\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{16,}"), REDACTED),
    (re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})"), REDACTED),
    (re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), REDACTED),
    (re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}"), REDACTED),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{35}"), REDACTED),
    (re.compile(r"\bnvapi-[A-Za-z0-9_-]{16,}"), REDACTED),
    # scheme://user:password@host -> scheme://user:[REDACTED]@host (user may be empty)
    (
        re.compile(r"(?P<prefix>\b[a-z][a-z0-9+.-]*://[^/:@\s]*:)[^/@\s]+@"),
        r"\g<prefix>" + REDACTED + "@",
    ),
    # key=value / key: value for sensitive key names
    (
        re.compile(
            r"(?i)\b(?P<key>[a-z0-9_.-]*(?:pass(?:word)?|secret|token|api[_-]?key)[a-z0-9_.-]*)"
            # optional closing quote of a JSON/YAML key: "password": "..."
            r"(?P<keyquote>['\"]?)(?P<sep>\s*[=:]\s*)(?P<quote>['\"]?)(?P<value>[^\s'\",;&]+)"
        ),
        r"\g<key>\g<keyquote>\g<sep>\g<quote>" + REDACTED,
    ),
)


def redact(text: str) -> str:
    """Return `text` with recognised secrets replaced by `[REDACTED]`."""
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def redact_value(value: Any) -> Any:
    """Redact strings, and recursively the values of mappings and sequences."""
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, Mapping):
        return redact_mapping(value)
    if isinstance(value, list | tuple):
        return type(value)(redact_value(item) for item in value)
    return value


def redact_mapping(data: Mapping[str, Any]) -> dict[str, Any]:
    """Redact a mapping: sensitive keys are masked entirely, other values pattern-scanned."""
    result: dict[str, Any] = {}
    for key, value in data.items():
        if _SENSITIVE_KEY.search(str(key)):
            result[key] = REDACTED
        else:
            result[key] = redact_value(value)
    return result


# Diagnostics only (logs): research content legitimately contains contact details,
# so reports and evidence are not PII-masked.
_EMAIL = re.compile(r"\b([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)\b")


def redact_diagnostics(value: Any) -> Any:
    """`redact_value`, plus masking of e-mail addresses (`a***@example.com`)."""
    redacted = redact_value(value)
    if isinstance(redacted, str):
        return _EMAIL.sub(lambda m: f"{m.group(1)}***@{m.group(2)}", redacted)
    if isinstance(redacted, dict):
        return {k: redact_diagnostics(v) for k, v in redacted.items()}
    if isinstance(redacted, list | tuple):
        return type(redacted)(redact_diagnostics(v) for v in redacted)
    return redacted
