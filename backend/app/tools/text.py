"""Text helpers shared by the network tools.

Everything here treats its input as untrusted data: it is cleaned and cut to
size, never interpreted.
"""

from __future__ import annotations

import html
import re
import unicodedata

from app.rag.normalize import normalize_text
from app.tools.base import MAX_SNIPPET_CHARS

_WHITESPACE = re.compile(r"\s+")
_TAG = re.compile(r"<[^<>]{0,2000}>")
_TOKEN = re.compile(r"[a-z0-9]+")
_IT_SECTOR = re.compile(r"\bIT\b")  # upper-case "IT" is the sector, not the pronoun

_STOPWORD_TEXT = """
    a about above after again against all also am an and any are as at be because been
    before being below between both but by can could did do does doing down during each
    few for from further had has have having he her here hers him his how i if in into is
    it its itself just me more most my no nor not now of off on once only or other our
    ours out over own same she should so some such than that the their theirs them then
    there these they this those through to too under until up very was we were what when
    where which while who whom why will with would you your yours next use using via per
    analyse analyze impact compare across recent research credible sources source market
"""
_STOPWORDS = frozenset(_STOPWORD_TEXT.split())
_PHRASES = (
    ("artificial intelligence", "ai"),
    ("generative ai", "genai"),
    ("machine learning", "ml"),
)
_SYNONYMS = {
    "job": "employment",
    "employ": "employment",
    "employed": "employment",
    "workforce": "employment",
    "labour": "labor",
    "health": "healthcare",
    "hospital": "healthcare",
    "school": "education",
    "teacher": "education",
    "factory": "manufacturing",
    "indian": "india",
}


def collapse_whitespace(text: str) -> str:
    return _WHITESPACE.sub(" ", text).strip()


def clean_text(text: str) -> str:
    """NFKC, control characters removed, whitespace collapsed to single spaces."""
    return collapse_whitespace(normalize_text(text))


def strip_tags(fragment: str) -> str:
    """Plain text of a small HTML fragment such as a search-result description."""
    return clean_text(html.unescape(_TAG.sub("", fragment)))


def truncate(text: str, limit: int = MAX_SNIPPET_CHARS) -> str:
    """Cut at a sentence (or word) boundary so the result fits in `limit` chars."""
    if len(text) <= limit:
        return text
    cut = text[: limit - 1]
    sentence_end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    if sentence_end >= limit * 0.6:
        return cut[: sentence_end + 1]
    space = cut.rfind(" ")
    if space >= limit * 0.6:
        cut = cut[:space]
    return cut.rstrip() + "…"


def _stem(token: str) -> str:
    if len(token) > 4 and token.endswith("ies"):
        return token[:-3] + "y"
    if len(token) > 3 and token.endswith("s") and not token.endswith(("ss", "us", "is")):
        return token[:-1]
    return token


def query_terms(text: str, *, expand: bool = True) -> list[str]:
    """Distinct content terms in first-seen order, stopwords removed.

    With `expand` (the fixture matcher), phrases fold to one term, tokens are lightly
    stemmed and near-synonyms merge ("jobs" -> "employment"). Without it (queries sent
    to search APIs) the literal words are kept. Upper-case "IT" always becomes
    "information technology" so the sector survives stopword removal.
    """
    normalized = unicodedata.normalize("NFKC", text)
    normalized = _IT_SECTOR.sub(" information technology ", normalized).lower()
    if expand:
        for phrase, replacement in _PHRASES:
            normalized = normalized.replace(phrase, replacement)
    terms: list[str] = []
    for token in _TOKEN.findall(normalized):
        if token in _STOPWORDS or (len(token) < 2 and not token.isdigit()):
            continue
        if expand:
            token = _SYNONYMS.get(_stem(token), _stem(token))
        if token not in terms:
            terms.append(token)
    return terms
