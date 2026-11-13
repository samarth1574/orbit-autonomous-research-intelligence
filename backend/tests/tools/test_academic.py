"""`academic_search`: arXiv Atom parsing, Semantic Scholar parsing, merge/dedupe, errors."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Any

import httpx
import pytest

from app.auth.principal import WorkspaceScope
from app.core.config import Settings
from app.tools.academic import (
    AcademicSearchTool,
    arxiv_search_query,
    merge_results,
    parse_arxiv_feed,
    parse_semantic_scholar,
)
from app.tools.base import ToolError, ToolInput, ToolItem
from tests.tools.helpers import FakeResolver, make_context, mock_client

ATOM = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"
      xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/"
      xmlns:arxiv="http://arxiv.org/schemas/atom">
  <title type="html">ArXiv Query: search_query=all:ai</title>
  <opensearch:totalResults>2</opensearch:totalResults>
  <entry>
    <id>http://arxiv.org/abs/2401.01234v2</id>
    <updated>2024-02-01T00:00:00Z</updated>
    <published>2024-01-05T18:00:00Z</published>
    <title>Labour Market Effects of
      Generative AI in India</title>
    <summary>  We estimate exposure of Indian
      occupations to generative AI.  </summary>
    <author><name>Example Author</name></author>
    <author><name>Second Sample</name></author>
    <arxiv:doi>10.5555/Fixture.Paper.1</arxiv:doi>
    <link href="http://arxiv.org/abs/2401.01234v2" rel="alternate" type="text/html"/>
    <arxiv:primary_category term="econ.GN"/>
  </entry>
  <entry>
    <id>http://arxiv.org/abs/hep-th/9901001v1</id>
    <published>1999-01-01T00:00:00Z</published>
    <title>An Old-Style Identifier Paper on Something</title>
    <summary></summary>
  </entry>
  <entry>
    <id>http://arxiv.org/api/errors#incorrect_id_format_for_1234</id>
    <title>Error</title>
    <summary>incorrect id format for 1234</summary>
  </entry>
</feed>"""

S2_PAYLOAD: dict[str, Any] = {
    "total": 3,
    "offset": 0,
    "data": [
        {
            "paperId": "s2-aaa",
            "externalIds": {"DOI": "10.5555/FIXTURE.PAPER.1", "ArXiv": "2401.01234", "CorpusId": 1},
            "url": "https://www.semanticscholar.org/paper/s2-aaa",
            "title": "Labour market effects of generative AI in India",
            "abstract": None,
            "venue": "Fixture Labour Review",
            "year": 2024,
            "publicationDate": None,
            "authors": [{"authorId": "1", "name": "Example Author"}],
        },
        {
            "paperId": "s2-bbb",
            "externalIds": {"CorpusId": 2},
            "url": "https://www.semanticscholar.org/paper/s2-bbb",
            "title": "Automation in Indian manufacturing plants",
            "abstract": "Robot density rose from 3 to 8 per 10,000 workers.",
            "venue": "",
            "year": None,
            "publicationDate": "2023-07-14",
            "authors": [],
        },
        {"paperId": "s2-ccc", "title": None},
    ],
}


def test_arxiv_query_uses_only_word_terms() -> None:
    query = arxiv_search_query("AI impact on India's IT jobs\" OR all:secret) AND (")
    assert query == (
        "all:ai AND all:india AND all:information AND all:technology AND all:jobs AND all:secret"
    )
    with pytest.raises(ToolError) as caught:
        arxiv_search_query("the of and")
    assert caught.value.code == "invalid_query"


def test_parse_arxiv_feed() -> None:
    items = parse_arxiv_feed(ATOM)
    assert [i.external_ids for i in items] == [
        {"arxiv_id": "2401.01234", "doi": "10.5555/fixture.paper.1"},
        {"arxiv_id": "hep-th/9901001"},
    ]
    first, second = items
    assert first.title == "Labour Market Effects of Generative AI in India"
    assert first.snippet == "We estimate exposure of Indian occupations to generative AI."
    assert first.evidence_type == "abstract"
    assert first.source_kind == "academic_paper"
    assert first.authors == ["Example Author", "Second Sample"]
    assert first.published_at == date(2024, 1, 5)
    assert first.publisher == "arXiv"
    assert first.url == "https://arxiv.org/abs/2401.01234"
    assert second.evidence_type == "metadata"  # no abstract
    assert second.snippet == second.title


@pytest.mark.parametrize(
    "body",
    [
        b'<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol">]><feed>&lol;</feed>',
        b"<feed><entry>",
        b"not xml at all",
    ],
)
def test_hostile_or_broken_feeds_are_rejected(body: bytes) -> None:
    with pytest.raises(ToolError) as caught:
        parse_arxiv_feed(body)
    assert caught.value.code == "upstream_invalid_response"


def test_parse_semantic_scholar() -> None:
    first, second = parse_semantic_scholar(S2_PAYLOAD)
    assert first.external_ids == {
        "semantic_scholar_id": "s2-aaa",
        "doi": "10.5555/fixture.paper.1",
        "arxiv_id": "2401.01234",
    }
    assert first.evidence_type == "metadata"  # abstract missing
    assert first.publisher == "Fixture Labour Review"
    assert first.published_at == date(2024, 1, 1)
    assert first.locator == {"date_precision": "year"}
    assert first.authors == ["Example Author"]
    assert second.evidence_type == "abstract"
    assert second.published_at == date(2023, 7, 14)
    assert second.publisher is None  # no venue and not on arXiv
    assert second.url == "https://www.semanticscholar.org/paper/s2-bbb"


@pytest.mark.parametrize("payload", [{"data": "nope"}, [], "x", {"data": [{"year": "abc"}]}])
def test_invalid_semantic_scholar_payload(payload: Any) -> None:
    with pytest.raises(ToolError) as caught:
        parse_semantic_scholar(payload)
    assert caught.value.code == "upstream_invalid_response"


def _paper(title: str, **fields: Any) -> ToolItem:
    values: dict[str, Any] = {
        "title": title,
        "snippet": fields.pop("snippet", title),
        "source_kind": "academic_paper",
        "evidence_type": fields.pop("evidence_type", "metadata"),
    }
    return ToolItem.model_validate(values | fields)


def test_merge_dedupes_by_doi_arxiv_and_title() -> None:
    s2 = parse_semantic_scholar(S2_PAYLOAD)
    arxiv = parse_arxiv_feed(ATOM)
    merged = merge_results(s2, arxiv)
    assert [m.title for m in merged] == [
        "Labour market effects of generative AI in India",
        "Automation in Indian manufacturing plants",
        "An Old-Style Identifier Paper on Something",
    ]
    paper = merged[0]
    assert paper.external_ids == {
        "semantic_scholar_id": "s2-aaa",
        "doi": "10.5555/fixture.paper.1",
        "arxiv_id": "2401.01234",
    }
    assert paper.evidence_type == "abstract"  # arXiv's abstract fills the gap
    assert paper.snippet.startswith("We estimate exposure")
    assert paper.published_at == date(2024, 1, 5)  # exact date beats year-only
    assert "date_precision" not in paper.locator
    assert paper.publisher == "Fixture Labour Review"  # venue beats "arXiv"

    by_title = merge_results(
        [_paper("A Study of Teacher Roles and Adaptive Learning")],
        [
            _paper(
                "A study of teacher roles, and adaptive learning!", external_ids={"arxiv_id": "1"}
            )
        ],
    )
    assert len(by_title) == 1
    assert by_title[0].external_ids == {"arxiv_id": "1"}

    short = merge_results([_paper("AI")], [_paper("AI")])
    assert len(short) == 2  # very short titles are not used as identity


def test_merge_interleaves_by_rank() -> None:
    a = [_paper(f"Semantic Scholar paper number {i}") for i in range(3)]
    b = [_paper(f"arXiv preprint number {i}") for i in range(2)]
    assert [m.title[-8:] for m in merge_results(a, b)] == [
        "number 0",
        "number 0",
        "number 1",
        "number 1",
        "number 2",
    ]


# --- Tool -------------------------------------------------------------------------

Route = Callable[[httpx.Request], httpx.Response]


def router(s2: Route, arxiv: Route, seen: list[httpx.Request]) -> Route:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.host == "api.semanticscholar.org":
            return s2(request)
        if request.url.host == "export.arxiv.org":
            return arxiv(request)
        raise AssertionError(f"unexpected host {request.url.host}")

    return handler


def s2_ok(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=S2_PAYLOAD)


def arxiv_ok(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, headers={"content-type": "application/atom+xml"}, content=ATOM)


def status(code: int) -> Route:
    return lambda request: httpx.Response(code)


async def _run(
    handler: Route,
    resolver: FakeResolver,
    settings: Settings,
    scope: WorkspaceScope,
    query: str = "generative AI India labour market",
) -> list[ToolItem]:
    async with mock_client(handler, resolver) as client:
        return await AcademicSearchTool().run(
            ToolInput(query=query, max_results=5), make_context(settings, scope, http=client)
        )


async def test_live_search_merges_both_sources(
    resolver: FakeResolver, settings: Settings, scope: WorkspaceScope
) -> None:
    seen: list[httpx.Request] = []
    items = await _run(router(s2_ok, arxiv_ok, seen), resolver, settings, scope)
    assert len(items) == 3
    s2_request = next(r for r in seen if r.url.host == "api.semanticscholar.org")
    assert s2_request.url.path == "/graph/v1/paper/search"
    assert s2_request.url.params["query"] == "generative AI India labour market"
    assert s2_request.url.params["limit"] == "5"
    assert set(s2_request.url.params["fields"].split(",")) >= {
        "title",
        "abstract",
        "year",
        "authors",
        "venue",
        "externalIds",
        "url",
    }
    assert "x-api-key" not in s2_request.headers
    arxiv_request = next(r for r in seen if r.url.host == "export.arxiv.org")
    assert arxiv_request.url.scheme == "https"
    assert arxiv_request.url.path == "/api/query"
    assert arxiv_request.url.params["search_query"].startswith("all:generative AND all:ai")
    assert arxiv_request.url.params["max_results"] == "5"


async def test_semantic_scholar_key_is_sent_when_configured(
    resolver: FakeResolver, make_settings: Callable[..., Settings], scope: WorkspaceScope
) -> None:
    seen: list[httpx.Request] = []
    settings = make_settings(semantic_scholar_api_key="s2-test-key")
    await _run(router(s2_ok, arxiv_ok, seen), resolver, settings, scope)
    s2_request = next(r for r in seen if r.url.host == "api.semanticscholar.org")
    assert s2_request.headers["x-api-key"] == "s2-test-key"
    arxiv_request = next(r for r in seen if r.url.host == "export.arxiv.org")
    assert "x-api-key" not in arxiv_request.headers


async def test_one_source_failing_still_returns_the_other(
    resolver: FakeResolver, settings: Settings, scope: WorkspaceScope
) -> None:
    items = await _run(router(status(429), arxiv_ok, []), resolver, settings, scope)
    assert [i.publisher for i in items] == ["arXiv", "arXiv"]
    items = await _run(router(s2_ok, status(503), []), resolver, settings, scope)
    assert len(items) == 2


@pytest.mark.parametrize(
    ("s2", "arxiv", "code"),
    [
        (status(429), status(503), "rate_limited"),
        (status(503), status(429), "rate_limited"),
        (status(500), status(502), "upstream_unavailable"),
        (status(403), status(400), "upstream_forbidden"),
    ],
)
async def test_both_sources_failing(
    resolver: FakeResolver,
    settings: Settings,
    scope: WorkspaceScope,
    s2: Route,
    arxiv: Route,
    code: str,
) -> None:
    with pytest.raises(ToolError) as caught:
        await _run(router(s2, arxiv, []), resolver, settings, scope)
    assert caught.value.code == code


async def test_api_redirect_off_host_is_blocked(
    resolver: FakeResolver, settings: Settings, scope: WorkspaceScope
) -> None:
    def off_host(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "https://public.example.org/steal"})

    seen: list[httpx.Request] = []
    with pytest.raises(ToolError) as caught:
        await _run(router(off_host, off_host, seen), resolver, settings, scope)
    assert caught.value.code == "ssrf_blocked"
    assert {r.url.host for r in seen} == {"api.semanticscholar.org", "export.arxiv.org"}


async def test_wrong_content_type_from_api(
    resolver: FakeResolver, settings: Settings, scope: WorkspaceScope
) -> None:
    def html(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, html="<p>captcha</p>")

    with pytest.raises(ToolError) as caught:
        await _run(router(html, html, []), resolver, settings, scope)
    assert caught.value.code == "unsupported_content_type"


def test_available_follows_setting(make_settings: Callable[..., Settings]) -> None:
    tool = AcademicSearchTool()
    assert tool.available(make_settings(), deterministic=False)
    assert tool.available(make_settings(), deterministic=True)
    disabled = make_settings(academic_search_enabled=False)
    assert not tool.available(disabled, deterministic=False)
    assert not tool.available(disabled, deterministic=True)


async def test_deterministic_mode_uses_academic_fixtures(
    resolver: FakeResolver, settings: Settings, scope: WorkspaceScope
) -> None:
    tool = AcademicSearchTool(resolver=resolver)
    context = make_context(settings, scope, deterministic=True)
    items = await tool.run(ToolInput(query="AI healthcare workforce India", max_results=4), context)
    assert len(items) == 4
    assert all(i.fixture and i.source_kind == "academic_paper" for i in items)
    assert resolver.calls == []
