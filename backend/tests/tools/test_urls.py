"""Canonical source identity (research engine §9.1)."""

from __future__ import annotations

import pytest

from app.tools.urls import canonical_url, normalize_arxiv_id, normalize_doi


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://Example.ORG/Path/Page", "https://example.org/Path/Page"),
        ("HTTP://example.org", "http://example.org/"),
        ("https://example.org:443/a", "https://example.org/a"),
        ("http://example.org:80/a", "http://example.org/a"),
        ("https://example.org:8443/a", "https://example.org:8443/a"),
        ("https://example.org/a#section-2", "https://example.org/a"),
        ("https://example.org/a?utm_source=x&utm_Medium=y&UTM_campaign=z", "https://example.org/a"),
        ("https://example.org/a?id=7&gclid=abc&fbclid=def", "https://example.org/a?id=7"),
        ("https://example.org/a?b=2&a=1&msclkid=q", "https://example.org/a?b=2&a=1"),
        ("https://example.org/s?q=a%20b&utm_term=t", "https://example.org/s?q=a%20b"),
        ("https://example.org/s?flag&utm_id=1", "https://example.org/s?flag"),
        ("https://user:password@example.org/private", "https://example.org/private"),
        ("https://example.org./x", "https://example.org/x"),
        ("https://bücher.example/", "https://xn--bcher-kva.example/"),
        ("http://[2001:DB8::1]:8080/x", "http://[2001:db8::1]:8080/x"),
        ("  https://example.org/trim  ", "https://example.org/trim"),
    ],
)
def test_canonical_url(url: str, expected: str) -> None:
    assert canonical_url(url) == expected


def test_canonical_url_is_idempotent() -> None:
    once = canonical_url("https://News.Example.com/a/b?x=1&utm_source=feed#top")
    assert canonical_url(once) == once


@pytest.mark.parametrize("url", ["", "example.org/a", "ftp://example.org/", "mailto:a@example.org"])
def test_canonical_url_rejects_non_http(url: str) -> None:
    with pytest.raises(ValueError, match="URL"):
        canonical_url(url)


def test_identifier_normalization() -> None:
    assert normalize_doi("https://doi.org/10.5555/ABC.123") == "10.5555/abc.123"
    assert normalize_doi("doi: 10.5555/X") == "10.5555/x"
    assert normalize_arxiv_id("arXiv:2101.00001v3") == "2101.00001"
    assert normalize_arxiv_id("http://arxiv.org/abs/hep-th/9901001v1") == "hep-th/9901001"
    assert normalize_arxiv_id("https://arxiv.org/pdf/2101.00001v2.pdf") == "2101.00001"
