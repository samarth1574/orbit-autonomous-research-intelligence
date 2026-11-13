"""Source identity helpers shared by tools and evidence normalization.

`canonical_url` implements the `url:` canonical key of docs/research-engine.md
§9.1: lower-cased scheme and host, default port, userinfo and fragment
removed, tracking parameters (`utm_*`, `gclid`, `fbclid`, ...) dropped. The
remaining query string keeps its original order and encoding, so two URLs
that differ only in tracking noise map to the same key.
"""

from __future__ import annotations

import contextlib
import re
from urllib.parse import unquote_plus, urlsplit

_DEFAULT_PORTS = {"http": 80, "https": 443}
_TRACKING_PARAMS = frozenset(
    {
        "gclid",
        "gclsrc",
        "dclid",
        "gbraid",
        "wbraid",
        "fbclid",
        "msclkid",
        "yclid",
        "igshid",
        "mc_cid",
        "mc_eid",
        "_ga",
        "_gl",
    }
)
_DOI_PREFIX = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", re.IGNORECASE)
_ARXIV_PREFIX = re.compile(r"^(?:arxiv:\s*|https?://(?:export\.)?arxiv\.org/(?:abs|pdf)/)", re.I)
_ARXIV_VERSION = re.compile(r"v\d+$")


def _is_tracking_param(name: str) -> bool:
    lowered = name.lower()
    return lowered.startswith("utm_") or lowered in _TRACKING_PARAMS


def canonical_url(url: str) -> str:
    """Canonical form of an absolute http(s) URL. Raises `ValueError` otherwise."""
    parts = urlsplit(url.strip())
    scheme = parts.scheme.lower()
    if scheme not in _DEFAULT_PORTS:
        raise ValueError("not an http(s) URL")
    host = (parts.hostname or "").rstrip(".")  # lower-cased, without userinfo or port
    if not host:
        raise ValueError("URL has no host")
    with contextlib.suppress(UnicodeError):  # else keep the lower-cased Unicode form
        host = host.encode("idna").decode("ascii")
    if ":" in host:
        host = f"[{host}]"
    port = parts.port  # raises ValueError for an invalid port
    netloc = host if port is None or port == _DEFAULT_PORTS[scheme] else f"{host}:{port}"

    kept = [
        pair
        for pair in parts.query.split("&")
        if pair and not _is_tracking_param(unquote_plus(pair.split("=", 1)[0]))
    ]
    path = parts.path or "/"
    query = "&".join(kept)
    return f"{scheme}://{netloc}{path}" + (f"?{query}" if query else "")


def normalize_doi(value: str) -> str:
    """Bare, lower-cased DOI (`10.1234/abc`) without resolver prefixes."""
    return _DOI_PREFIX.sub("", value.strip()).strip().lower()


def normalize_arxiv_id(value: str) -> str:
    """arXiv identifier without prefix or version suffix (`2101.00001`)."""
    bare = _ARXIV_PREFIX.sub("", value.strip()).strip()
    bare = bare.removesuffix(".pdf")
    return _ARXIV_VERSION.sub("", bare).lower()
