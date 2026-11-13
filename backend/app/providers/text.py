"""Deterministic text normalisation shared by the lexical embedding and reranker.

Pure functions with no locale, hash-seed or platform dependence, so the same
input yields the same tokens in every process.
"""

from __future__ import annotations

import re
import unicodedata

# Letters/digits runs; apostrophes inside words are dropped by normalisation.
_TOKEN = re.compile(r"[^\W_]+", re.UNICODE)

# Small English function-word list: these carry almost no retrieval signal.
# fmt: off
STOPWORDS = frozenset(
    {
        "a", "an", "and", "are", "as", "at", "be", "been", "but", "by", "for", "from", "has",
        "have", "he", "her", "his", "i", "if", "in", "into", "is", "it", "its", "of", "on", "or",
        "our", "she", "so", "than", "that", "the", "their", "them", "then", "there", "these",
        "they", "this", "to", "was", "we", "were", "what", "when", "where", "which", "who", "will",
        "with", "you", "your",
    }
)
# fmt: on


def normalize(text: str) -> str:
    """NFKC-normalise, case-fold and strip combining marks (so 'Café' == 'cafe')."""
    decomposed = unicodedata.normalize("NFKD", unicodedata.normalize("NFKC", text).casefold())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def tokenize(text: str, *, drop_stopwords: bool = True) -> list[str]:
    """Word tokens of `text` in order.

    Stopwords are removed unless that would leave nothing (a query made only
    of function words still gets a representation).
    """
    tokens = _TOKEN.findall(normalize(text))
    if not drop_stopwords:
        return tokens
    content = [token for token in tokens if token not in STOPWORDS]
    return content or tokens
