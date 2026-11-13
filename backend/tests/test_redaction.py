"""Redaction tests. Fake secrets are assembled at runtime so the repository
secrets scan does not flag this file."""

from __future__ import annotations

import json
import logging

import pytest

from app.core.context import request_id_var
from app.core.logging import JsonFormatter
from app.core.redaction import REDACTED, redact, redact_mapping

FAKE_JWT = "eyJ" + "a" * 20 + ".eyJ" + "b" * 20 + "." + "c" * 20
FAKE_ANTHROPIC = "sk-ant-" + "x" * 30
FAKE_OPENAI = "sk-proj-" + "y" * 40
FAKE_GITHUB = "ghp_" + "Z" * 36
FAKE_AWS = "AKIA" + "ABCDEFGHIJKLMNOP"
FAKE_NVIDIA = "nvapi-" + "n" * 24
FAKE_KEY_BLOCK = "-----BEGIN " + "PRIVATE KEY-----\nabc\n-----END " + "PRIVATE KEY-----"


@pytest.mark.parametrize(
    "secret",
    [FAKE_JWT, FAKE_ANTHROPIC, FAKE_OPENAI, FAKE_GITHUB, FAKE_AWS, FAKE_NVIDIA, FAKE_KEY_BLOCK],
)
def test_known_token_formats_are_redacted(secret: str) -> None:
    redacted = redact(f"value: {secret} end")
    assert secret not in redacted
    assert REDACTED in redacted


def test_bearer_tokens_keep_scheme_but_lose_token() -> None:
    token = "t" * 40
    assert redact(f"Authorization: Bearer {token}") == f"Authorization: Bearer {REDACTED}"


def test_credentials_in_urls_are_redacted() -> None:
    url = "postgresql://orbit:" + "hunter2" + "@db:5432/orbit"
    assert redact(url) == f"postgresql://orbit:{REDACTED}@db:5432/orbit"


def test_credentials_in_urls_with_empty_user_are_redacted() -> None:
    url = "redis://:" + "realpass99" + "@cache:6379/0"
    assert redact(url) == f"redis://:{REDACTED}@cache:6379/0"


def test_urls_without_credentials_are_unchanged() -> None:
    text = "see https://example.org:8443/path?q=1 and http://localhost:5173/"
    assert redact(text) == text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("api_key=" + "abc123secret", f"api_key={REDACTED}"),
        ('password: "' + "hunter2" + '"', f'password: "{REDACTED}"'),
        ("CLERK_SECRET_KEY=" + "value123", f"CLERK_SECRET_KEY={REDACTED}"),
    ],
)
def test_sensitive_key_value_pairs_are_redacted(text: str, expected: str) -> None:
    assert redact(text) == expected


def test_ordinary_research_text_is_unchanged() -> None:
    text = "The 2024 survey found 42% growth in task-orchestration-pipeline adoption across IT."
    assert redact(text) == text


def test_mappings_mask_sensitive_keys_and_scan_other_values() -> None:
    data = {
        "Authorization": "Bearer abc",
        "nested": {"token": "abc", "note": FAKE_ANTHROPIC},
        "items": ["plain", FAKE_GITHUB],
        "count": 3,
    }
    assert redact_mapping(data) == {
        "Authorization": REDACTED,
        "nested": {"token": REDACTED, "note": REDACTED},
        "items": ["plain", REDACTED],
        "count": 3,
    }


def test_json_formatter_redacts_message_extras_and_includes_request_id() -> None:
    record = logging.makeLogRecord(
        {
            "name": "orbit.test",
            "levelno": logging.INFO,
            "levelname": "INFO",
            "msg": "calling provider with %s",
            "args": (FAKE_OPENAI,),
            "headers": {"authorization": "Bearer " + "q" * 30},
        }
    )
    token = request_id_var.set("req-12345678")
    try:
        payload = json.loads(JsonFormatter().format(record))
    finally:
        request_id_var.reset(token)

    assert payload["message"] == f"calling provider with {REDACTED}"
    assert payload["headers"] == {"authorization": REDACTED}
    assert payload["request_id"] == "req-12345678"
    assert payload["level"] == "INFO"


def test_json_formatter_masks_email_addresses_in_diagnostics() -> None:
    record = logging.makeLogRecord(
        {
            "name": "orbit.test",
            "levelno": logging.WARNING,
            "levelname": "WARNING",
            "msg": "provisioning failed for %s",
            "args": ("researcher.one@example.org",),
            "contact": {"owner": "ops+alerts@example.co.uk"},
        }
    )
    payload = json.loads(JsonFormatter().format(record))
    assert payload["message"] == "provisioning failed for r***@example.org"
    assert payload["contact"] == {"owner": "o***@example.co.uk"}


def test_report_redaction_keeps_contact_details_in_research_text() -> None:
    # PII masking is for diagnostics only; reports may legitimately cite contacts.
    text = "Contact the statistics office at data@stats.example.gov for the series."
    assert redact(text) == text


def test_json_quoted_sensitive_keys_are_redacted() -> None:
    value = "q" * 20
    assert redact('{"password": "' + value + '"}') == '{"password": "' + REDACTED + '"}'
    assert redact("{'api_key': '" + value + "'}") == "{'api_key': '" + REDACTED + "'}"
