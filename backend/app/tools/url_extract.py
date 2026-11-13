"""`url_extract`: SSRF-guarded GET of one URL and readable-text extraction.

HTML is reduced with the stdlib parser: scripts, styles, navigation, footers,
asides, form controls, embedded objects and *hidden* elements (`hidden`,
`aria-hidden="true"`, inline `display:none` / `visibility:hidden` — a common
place to hide injected instructions) are dropped, comments are ignored,
whitespace is collapsed. PDFs go through the upload parser (pypdf). The page
is split into passages and the most informative ones (long, sentence-like,
numeric, few links) are returned as `quotation` items. The text remains
untrusted data (security model §7.1).
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, replace
from datetime import date
from html.parser import HTMLParser
from typing import Any
from urllib.parse import unquote, urlsplit

from app.core.config import Settings
from app.rag.detect import PDF
from app.rag.parsing import ParseError, parse_document
from app.tools.base import (
    MAX_SNIPPET_CHARS,
    ToolCapability,
    ToolContext,
    ToolError,
    ToolInput,
    ToolItem,
    ToolSpec,
    ToolStatus,
)
from app.tools.fixtures import FixtureCorpus, default_corpus
from app.tools.http import (
    DEFAULT_POLICY,
    FetchResult,
    Resolver,
    check_url,
    decode_body,
    guarded_client,
    guarded_get,
)
from app.tools.text import clean_text, truncate

MAX_PASSAGES = 3
MIN_PASSAGE_CHARS = 40
_TARGET_PASSAGE_CHARS = 900
_STANDALONE_CHARS = 200  # paragraphs this long start their own passage
_MAX_LINK_RATIO = 0.6  # blocks that are mostly link text (menus, link lists) are dropped
_MAX_TITLE_CHARS = 500

_SKIP_TAGS = frozenset(
    {
        "script",
        "style",
        "noscript",
        "template",
        "nav",
        "footer",
        "aside",
        "svg",
        "math",
        "iframe",
        "object",
        "embed",
        "canvas",
        "button",
        "select",
        "textarea",
        "dialog",
    }
)
_VOID_TAGS = frozenset(
    {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "wbr"}
)
_BLOCK_TAGS = frozenset(
    {
        "address",
        "article",
        "blockquote",
        "br",
        "caption",
        "dd",
        "details",
        "div",
        "dl",
        "dt",
        "figcaption",
        "figure",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "header",
        "hr",
        "li",
        "main",
        "ol",
        "p",
        "pre",
        "section",
        "summary",
        "table",
        "td",
        "th",
        "tr",
        "ul",
    }
)
_HEADINGS = frozenset({"h1", "h2", "h3"})
_HIDDEN_STYLE = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden", re.IGNORECASE)
_DATE_META = (
    "article:published_time",
    "citation_publication_date",
    "datepublished",
    "dc.date",
    "dcterms.date",
    "date",
)
_SENTENCE_END = re.compile(r"[.!?](?:\s|$)")
_NUMBER = re.compile(r"\d[\d,.]*%?")
_META_CHARSET = re.compile(rb"<meta[^>]{0,200}charset=[\"']?([A-Za-z0-9_.:-]{1,40})", re.IGNORECASE)


@dataclass
class _Block:
    text: str
    link_chars: int = 0
    section: str | None = None
    page: int | None = None
    heading: bool = False


class _ReadableTextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[_Block] = []
        self.title = ""
        self.meta: dict[str, str] = {}
        self.authors: list[str] = []
        self._first_h1 = ""
        self._buffer: list[str] = []
        self._link_chars = 0
        self._link_depth = 0
        self._skip_tag: str | None = None
        self._skip_depth = 0
        self._in_title = False
        self._heading: str | None = None
        self._heading_parts: list[str] = []
        self._section: str | None = None

    # -- skipping ------------------------------------------------------------------

    @staticmethod
    def _hidden(attrs: dict[str, str | None]) -> bool:
        if "hidden" in attrs or (attrs.get("aria-hidden") or "").lower() == "true":
            return True
        return bool(_HIDDEN_STYLE.search(attrs.get("style") or ""))

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._skip_tag is not None:
            if tag == self._skip_tag:
                self._skip_depth += 1
            return
        attributes = {name.lower(): value for name, value in attrs}
        if tag == "meta":
            self._meta(attributes)
            return
        if tag in _VOID_TAGS:
            if tag in _BLOCK_TAGS:
                self._flush()
            return
        if tag in _SKIP_TAGS or self._hidden(attributes):
            self._flush()
            self._skip_tag, self._skip_depth = tag, 1
            return
        if tag == "title":
            self._in_title = True
        elif tag in _HEADINGS:
            self._flush()
            self._heading, self._heading_parts = tag, []
        elif tag == "a":
            self._link_depth += 1
        elif tag in _BLOCK_TAGS:
            self._flush()

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._skip_tag is None and tag == "meta":
            self._meta({name.lower(): value for name, value in attrs})
        elif self._skip_tag is None and tag in _BLOCK_TAGS:
            self._flush()

    def handle_endtag(self, tag: str) -> None:
        if self._skip_tag is not None:
            if tag == self._skip_tag:
                self._skip_depth -= 1
                if self._skip_depth == 0:
                    self._skip_tag = None
            return
        if tag == "title":
            self._in_title = False
        elif tag == "a":
            self._link_depth = max(0, self._link_depth - 1)
        elif tag == self._heading:
            heading = clean_text(" ".join(self._heading_parts))
            if heading:
                self._section = heading
                if tag == "h1" and not self._first_h1:
                    self._first_h1 = heading
            self._flush(heading=True)
            self._heading = None
        elif tag in _BLOCK_TAGS:
            self._flush()

    def handle_data(self, data: str) -> None:
        if self._skip_tag is not None:
            return
        if self._in_title:
            if not self.title:
                self.title = clean_text(data)
            return
        self._buffer.append(data)
        if self._heading is not None:
            self._heading_parts.append(data)
        if self._link_depth:
            self._link_chars += len(data.strip())

    # -- helpers -------------------------------------------------------------------

    def _meta(self, attrs: dict[str, str | None]) -> None:
        key = (attrs.get("property") or attrs.get("name") or attrs.get("itemprop") or "").lower()
        content = clean_text(attrs.get("content") or "")
        if not key or not content:
            return
        if key in ("author", "citation_author"):
            if content not in self.authors and len(self.authors) < 20:
                self.authors.append(content[:200])
        else:
            self.meta.setdefault(key, content)

    def _flush(self, *, heading: bool = False) -> None:
        text = clean_text(" ".join(self._buffer))
        if text:
            links = min(self._link_chars, len(text))
            self.blocks.append(_Block(text, links, self._section, heading=heading))
        self._buffer, self._link_chars = [], 0

    def close(self) -> None:
        super().close()
        self._flush()

    @property
    def best_title(self) -> str:
        return self.title or self.meta.get("og:title", "") or self._first_h1


@dataclass(frozen=True)
class Extracted:
    title: str
    passages: list[tuple[str, dict[str, Any], float]]  # text, locator, score
    authors: list[str]
    published_at: date | None


def _parse_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError:
        return None


def _score(text: str, link_chars: int) -> float:
    length = len(text)
    link_ratio = link_chars / length if length else 1.0
    numbers = len(_NUMBER.findall(text))
    sentences = len(_SENTENCE_END.findall(text))
    return round(
        min(length, 1500) / 1500
        + 0.15 * min(numbers, 8)
        + 0.1 * min(sentences, 8)
        - 1.5 * link_ratio,
        6,
    )


def _split_long(text: str, limit: int = MAX_SNIPPET_CHARS) -> list[str]:
    pieces: list[str] = []
    while len(text) > limit:
        piece = truncate(text, limit).removesuffix("…").rstrip()
        pieces.append(piece)
        text = text[len(piece) :].lstrip()
    if text:
        pieces.append(text)
    return pieces


def build_passages(blocks: list[_Block], limit: int) -> list[tuple[str, dict[str, Any], float]]:
    """Group consecutive blocks into passages and return the `limit` best ones.

    Locators carry character offsets into the extracted text (blocks joined with
    blank lines), plus the PDF page or the nearest preceding heading.
    """
    candidates: list[tuple[str, dict[str, Any], float, int]] = []
    offset = 0
    group: list[tuple[str, int, int, bool]] = []  # text, char_start, link_chars, heading
    group_key: tuple[int | None, str | None] = (None, None)

    def emit() -> None:
        if not group:
            return
        text = "\n\n".join(part for part, _, _, _ in group)
        start = group[0][1]
        links = sum(link for _, _, link, _ in group)
        locator: dict[str, Any] = {"char_start": start, "char_end": start + len(text)}
        if group_key[0] is not None:
            locator["page"] = group_key[0]
        if group_key[1]:
            locator["section_path"] = group_key[1]
        if len(text) >= MIN_PASSAGE_CHARS:
            candidates.append((text, locator, _score(text, links), len(candidates)))
        group.clear()

    for block in blocks:
        if not block.heading and block.link_chars > _MAX_LINK_RATIO * len(block.text):
            continue
        key = (block.page, block.section)
        for piece in _split_long(block.text):
            projected = sum(len(p) + 2 for p, _, _, _ in group) + len(piece)
            only_heading = all(is_heading for _, _, _, is_heading in group)
            if group and (
                key != group_key
                or projected > _TARGET_PASSAGE_CHARS
                or (len(piece) >= _STANDALONE_CHARS and not only_heading)
            ):
                emit()
            group_key = key
            links = block.link_chars * len(piece) // max(len(block.text), 1)
            group.append((piece, offset, links, block.heading))
            offset += len(piece) + 2
    emit()
    if not candidates:
        return []
    ranked = sorted(candidates, key=lambda c: (-c[2], c[3]))[:limit]
    return [(text, locator, score) for text, locator, score, _ in ranked]


def extract_html(markup: str, limit: int = MAX_PASSAGES) -> Extracted:
    parser = _ReadableTextParser()
    parser.feed(markup)
    parser.close()
    blocks = list(parser.blocks)
    description = parser.meta.get("description") or parser.meta.get("og:description")
    if description and not any(len(b.text) >= MIN_PASSAGE_CHARS for b in blocks):
        blocks = [_Block(description)]  # nothing substantial in the body
    published: date | None = None
    for key in _DATE_META:
        published = _parse_date(parser.meta.get(key))
        if published is not None:
            break
    return Extracted(parser.best_title, build_passages(blocks, limit), parser.authors, published)


def extract_text(text: str, limit: int = MAX_PASSAGES) -> Extracted:
    paragraphs = [clean_text(p) for p in re.split(r"\n\s*\n", text)]
    blocks = [_Block(p) for p in paragraphs if p]
    return Extracted("", build_passages(blocks, limit), [], None)


def extract_pdf(data: bytes, limit: int = MAX_PASSAGES) -> Extracted:
    try:
        parsed = parse_document(PDF, data)
    except ParseError as exc:
        raise ToolError("extraction_failed") from exc
    blocks = [_Block(clean_text(b.text), page=b.page) for b in parsed.blocks]
    return Extracted("", build_passages([b for b in blocks if b.text], limit), [], None)


def _fallback_title(url: str) -> str:
    parts = urlsplit(url)
    name = unquote(parts.path.rstrip("/").rsplit("/", 1)[-1])
    return clean_text(name) or parts.hostname or url


def _extract(result: FetchResult, limit: int) -> Extracted:
    if result.media_type == "application/pdf":
        return extract_pdf(result.content, limit)
    if result.charset is None and result.media_type != "text/plain":
        declared = _META_CHARSET.search(result.content[:4096])
        if declared:
            result = replace(result, charset=declared.group(1).decode("ascii").lower())
    text = decode_body(result)
    if result.media_type == "text/plain":
        return extract_text(text, limit)
    return extract_html(text, limit)


def items_from_extraction(extracted: Extracted, url: str) -> list[ToolItem]:
    host = (urlsplit(url).hostname or "").lower() or None
    title = (extracted.title or _fallback_title(url))[:_MAX_TITLE_CHARS]
    return [
        ToolItem(
            title=title,
            snippet=truncate(text),
            source_kind="web_page",
            evidence_type="quotation",
            url=url,
            publisher=host,
            authors=extracted.authors,
            published_at=extracted.published_at,
            locator=locator,
            score=score,
        )
        for text, locator, score in extracted.passages
    ]


class UrlExtractTool:
    spec = ToolSpec(
        name="url_extract",
        version="1.0",
        description=(
            "Fetch one public http(s) URL (the query) and return its most informative "
            "text passages. HTML, plain text and PDF only."
        ),
        capability=ToolCapability.URL_FETCH,
        network_access=True,
        timeout_seconds=20.0,
        max_results=MAX_PASSAGES,
    )

    def __init__(
        self, *, resolver: Resolver | None = None, corpus: FixtureCorpus | None = None
    ) -> None:
        self._resolver = resolver
        self._corpus = corpus

    def available(self, settings: Settings, *, deterministic: bool) -> bool:
        return True  # deterministic runs can only reach URLs in the fixture set

    async def run(self, call: ToolInput, context: ToolContext) -> list[ToolItem]:
        url = call.query.strip()
        check_url(url, DEFAULT_POLICY)  # scheme, userinfo, port, literal addresses
        if context.deterministic:
            corpus = self._corpus or default_corpus()
            item = corpus.by_url(url)
            if item is None:
                raise ToolError("fixture_url_not_found", ToolStatus.BLOCKED)
            return [item]
        async with guarded_client(context.http, resolver=self._resolver) as client:
            result = await guarded_get(client, url, policy=DEFAULT_POLICY)
        extracted = await asyncio.to_thread(_extract, result, min(call.max_results, MAX_PASSAGES))
        items = items_from_extraction(extracted, result.url)
        if not items:
            raise ToolError("empty_content")
        return items
