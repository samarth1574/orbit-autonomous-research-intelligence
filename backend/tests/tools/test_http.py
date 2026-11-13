"""SSRF guard (security model §7.2): URL policy, address policy, redirects, limits, pinning."""

from __future__ import annotations

import asyncio
import gzip
import ipaddress
import ssl
from collections.abc import AsyncIterator, Iterable

import httpcore
import httpx
import pytest

from app.tools.base import ToolError, ToolStatus
from app.tools.http import (
    DEFAULT_POLICY,
    JSON_CONTENT_TYPES,
    FetchPolicy,
    GuardedAsyncClient,
    GuardedTransport,
    PinnedNetworkBackend,
    SSRFBlockedError,
    api_policy,
    check_url,
    decode_body,
    guarded_client,
    guarded_get,
    is_public_address,
    parse_ip_literal,
    resolve_public,
)
from tests.tools.helpers import PUBLIC_IP, FakeResolver, mock_client

HTML = {"content-type": "text/html; charset=utf-8"}


def ok(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, headers=HTML, content=b"<p>hello</p>")


# --- URL policy ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("url", "reason"),
    [
        ("ftp://public.example.org/file", "scheme"),
        ("file:///etc/passwd", "scheme"),
        ("gopher://public.example.org/", "scheme"),
        ("javascript:alert(1)", "scheme"),
        ("//public.example.org/x", "scheme"),
        ("http://user:password@public.example.org/", "userinfo"),
        ("http://user@public.example.org/", "userinfo"),
        ("http://public.example.org\\@127.0.0.1/", "userinfo"),
        ("http://public.example.org:8080/", "port"),
        ("https://public.example.org:22/", "port"),
        ("http://127.0.0.1/", "address"),
        ("http://127.255.0.9/", "address"),
        ("http://10.1.2.3/", "address"),
        ("http://172.16.0.1/", "address"),
        ("http://192.168.0.10/", "address"),
        ("http://169.254.169.254/latest/meta-data/", "address"),
        ("http://100.64.0.1/", "address"),
        ("http://0.0.0.0/", "address"),
        ("http://224.0.0.1/", "address"),
        ("http://240.0.0.1/", "address"),
        ("http://255.255.255.255/", "address"),
        ("http://198.18.0.1/", "address"),
        ("http://192.0.2.10/", "address"),
        ("http://2130706433/", "address"),  # 127.0.0.1 as a decimal integer
        ("http://0x7f.0.0.1/", "address"),
        ("http://127.1/", "address"),
        ("http://017700000001/", "address"),  # octal
        ("http://[::1]/", "address"),
        ("http://[::]/", "address"),
        ("http://[fc00::1]/", "address"),
        ("http://[fd12:3456::1]/", "address"),
        ("http://[fe80::1]/", "address"),
        ("http://[fe80::1%25eth0]/", "address"),
        ("http://[ff02::1]/", "address"),
        ("http://[2001:db8::1]/", "address"),
        ("http://[::ffff:127.0.0.1]/", "address"),
        ("http://[::ffff:169.254.169.254]/", "address"),
        ("http://[::ffff:10.0.0.1]/", "address"),
        ("http://[::127.0.0.1]/", "address"),  # IPv4-compatible
        ("http://[64:ff9b::a9fe:a9fe]/", "address"),  # NAT64 of 169.254.169.254
        ("http://[2002:7f00:1::]/", "address"),  # 6to4 of 127.0.0.1
        ("http://localhost/", "host"),
        ("http://LOCALHOST./", "host"),
        ("http://app.localhost/", "host"),
        ("http://printer.local/", "host"),
        ("http://metadata.google.internal/", "host"),
        ("http://db.internal/", "host"),
        ("http://intranet/", "host"),  # single-label names resolve via search domains
        ("http://exa mple.org/", "host"),
    ],
)
def test_url_policy_blocks(url: str, reason: str) -> None:
    with pytest.raises(SSRFBlockedError) as caught:
        check_url(url)
    assert caught.value.reason == reason
    assert caught.value.code == "ssrf_blocked"
    assert caught.value.status is ToolStatus.BLOCKED


@pytest.mark.parametrize(
    ("url", "host", "port"),
    [
        ("https://public.example.org/a?b=1", "public.example.org", 443),
        ("http://public.example.org/", "public.example.org", 80),
        ("http://public.example.org:443/", "public.example.org", 443),
        ("https://PUBLIC.Example.org./x", "public.example.org.", 443),
        ("http://bücher.example.org/", "xn--bcher-kva.example.org", 80),
        ("http://8.8.8.8/", "8.8.8.8", 80),
        ("http://[2606:4700:4700::1111]/", "2606:4700:4700::1111", 80),
        ("http://[::ffff:8.8.8.8]/", "::ffff:8.8.8.8", 80),  # mapped public: embedded IPv4 checked
    ],
)
def test_url_policy_allows_public(url: str, host: str, port: int) -> None:
    target = check_url(url)
    assert target.host == host
    assert target.port == port


@pytest.mark.parametrize("url", ["", "   ", "http:///nohost", "https://" + "a" * 2100 + ".org/"])
def test_invalid_urls(url: str) -> None:
    with pytest.raises(ToolError) as caught:
        check_url(url)
    assert caught.value.code == "invalid_url"
    assert caught.value.status is ToolStatus.BLOCKED


def test_extra_ports_only_when_explicitly_allowed() -> None:
    url = "https://public.example.org:8443/"
    with pytest.raises(SSRFBlockedError):
        check_url(url)
    policy = FetchPolicy(allowed_ports=frozenset({80, 443, 8443}))
    assert check_url(url, policy).port == 8443


def test_host_allowlist_for_apis() -> None:
    policy = api_policy("api.semanticscholar.org", JSON_CONTENT_TYPES)
    assert check_url("https://api.semanticscholar.org/graph/v1/paper/search", policy)
    with pytest.raises(SSRFBlockedError) as caught:
        check_url("https://public.example.org/", policy)
    assert caught.value.reason == "host_not_allowed"


def test_policy_limits_validated() -> None:
    with pytest.raises(ValueError, match="max_redirects"):
        FetchPolicy(max_redirects=4)
    with pytest.raises(ValueError, match="positive"):
        FetchPolicy(max_bytes=0)


# --- Address policy -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("address", "public"),
    [
        ("93.184.216.34", True),
        ("8.8.8.8", True),
        ("2606:4700:4700::1111", True),
        ("::ffff:8.8.8.8", True),
        ("127.0.0.1", False),
        ("10.255.255.255", False),
        ("172.31.0.1", False),
        ("192.168.1.1", False),
        ("169.254.169.254", False),
        ("100.127.255.254", False),
        ("0.0.0.0", False),  # noqa: S104 - an address under test, not a bind
        ("192.0.0.8", False),
        ("203.0.113.7", False),
        ("198.51.100.1", False),
        ("239.255.255.250", False),
        ("::1", False),
        ("::", False),
        ("fc00::1", False),
        ("fe80::abcd", False),
        ("fec0::1", False),
        ("ff05::2", False),
        ("2001:db8::5", False),
        ("2001::1", False),  # Teredo
        ("::ffff:127.0.0.1", False),
        ("::ffff:192.168.0.1", False),
        ("64:ff9b::7f00:1", False),
        ("64:ff9b::808:808", True),  # NAT64 of 8.8.8.8
        ("2002:0a00:0001::", False),  # 6to4 of 10.0.0.1
    ],
)
def test_address_policy(address: str, public: bool) -> None:
    assert is_public_address(ipaddress.ip_address(address)) is public


def test_legacy_ipv4_forms_are_decoded() -> None:
    assert str(parse_ip_literal("2130706433")) == "127.0.0.1"
    assert str(parse_ip_literal("0x7f.1")) == "127.0.0.1"
    assert str(parse_ip_literal("10.1")) == "10.0.0.1"
    assert parse_ip_literal("public.example.org") is None
    assert parse_ip_literal("1.2.3.example.org") is None


@pytest.mark.parametrize(
    "host", ["internal.example.org", "metadata.example.org", "v6private.example.org"]
)
async def test_hostname_resolving_to_private_is_blocked(resolver: FakeResolver, host: str) -> None:
    with pytest.raises(SSRFBlockedError) as caught:
        await resolve_public(host, 80, resolver, dns_timeout=1)
    assert caught.value.reason == "address"


async def test_every_resolved_address_must_be_public(resolver: FakeResolver) -> None:
    with pytest.raises(SSRFBlockedError):
        await resolve_public("mixed.example.org", 80, resolver, dns_timeout=1)


async def test_mapped_ipv6_answer_is_unwrapped(resolver: FakeResolver) -> None:
    with pytest.raises(SSRFBlockedError):
        await resolve_public("mapped.example.org", 80, resolver, dns_timeout=1)


async def test_dns_failures_have_safe_codes(resolver: FakeResolver) -> None:
    with pytest.raises(ToolError) as caught:
        await resolve_public("nxdomain.example.org", 80, resolver, dns_timeout=1)
    assert caught.value.code == "dns_resolution_failed"

    async def slow(host: str, port: int) -> list[str]:
        await asyncio.sleep(5)
        return [PUBLIC_IP]

    with pytest.raises(ToolError) as caught:
        await resolve_public("public.example.org", 80, slow, dns_timeout=0.01)
    assert caught.value.code == "dns_timeout"
    assert caught.value.status is ToolStatus.TIMEOUT

    async def empty(host: str, port: int) -> list[str]:
        return []

    with pytest.raises(ToolError) as caught:
        await resolve_public("public.example.org", 80, empty, dns_timeout=1)
    assert caught.value.code == "dns_resolution_failed"


# --- Fetching -----------------------------------------------------------------------


async def test_public_fetch(resolver: FakeResolver) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, headers=HTML, content="<p>héllo</p>".encode())

    async with mock_client(handler, resolver) as client:
        result = await guarded_get(client, "https://public.example.org/page")
    assert result.url == "https://public.example.org/page"
    assert result.media_type == "text/html"
    assert result.charset == "utf-8"
    assert decode_body(result) == "<p>héllo</p>"
    assert resolver.calls == ["public.example.org"]
    assert seen[0].headers["user-agent"].startswith("Mozilla/5.0 (compatible; ORBIT")
    assert "@" not in seen[0].headers["user-agent"]  # no personal contact details


async def test_private_resolution_never_reaches_transport(resolver: FakeResolver) -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return ok(request)

    async with mock_client(handler, resolver) as client:
        for url in ("http://internal.example.org/", "http://metadata.example.org/latest"):
            with pytest.raises(SSRFBlockedError):
                await guarded_get(client, url)
    assert calls == []


def redirect(location: str, status: int = 302) -> httpx.Response:
    return httpx.Response(status, headers={"location": location})


@pytest.mark.parametrize(
    "location",
    [
        "http://127.0.0.1/admin",
        "http://169.254.169.254/latest/meta-data/",
        "http://internal.example.org/",
        "http://[::1]/",
        "file:///etc/passwd",
        "http://user:password@public.example.org/",
        "http://public.example.org:6379/",
        "http://localhost/",
    ],
)
async def test_redirect_to_blocked_destination(resolver: FakeResolver, location: str) -> None:
    hits: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        hits.append(str(request.url))
        return redirect(location)

    async with mock_client(handler, resolver) as client:
        with pytest.raises(SSRFBlockedError):
            await guarded_get(client, "https://public.example.org/start")
    assert hits == ["https://public.example.org/start"]  # the blocked hop is never requested


async def test_redirects_followed_and_revalidated(resolver: FakeResolver) -> None:
    chain = {
        "/a": redirect("/b", 301),
        "/b": redirect("https://other.example.org/c", 307),
        "/c": redirect("//public.example.org/d", 308),
    }

    def handler(request: httpx.Request) -> httpx.Response:
        return chain.get(request.url.path) or ok(request)

    async with mock_client(handler, resolver) as client:
        result = await guarded_get(client, "https://public.example.org/a")
    assert result.url == "https://public.example.org/d"
    assert result.redirects == (
        "https://public.example.org/b",
        "https://other.example.org/c",
        "https://public.example.org/d",
    )
    assert resolver.calls == [
        "public.example.org",
        "public.example.org",
        "other.example.org",
        "public.example.org",
    ]


async def test_too_many_redirects(resolver: FakeResolver) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        step = int(request.url.path.strip("/") or 0)
        return redirect(f"/{step + 1}")

    async with mock_client(handler, resolver) as client:
        with pytest.raises(ToolError) as caught:
            await guarded_get(client, "https://public.example.org/0")
    assert caught.value.code == "too_many_redirects"


async def test_redirect_without_location(resolver: FakeResolver) -> None:
    async with mock_client(lambda r: httpx.Response(302), resolver) as client:
        with pytest.raises(ToolError) as caught:
            await guarded_get(client, "https://public.example.org/")
    assert caught.value.code == "redirect_invalid"


async def test_credentials_not_forwarded_across_hosts(resolver: FakeResolver) -> None:
    seen: dict[str, str | None] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen[f"{request.url.host}{request.url.path}"] = request.headers.get("x-api-key")
        if request.url.path == "/same":
            return redirect("/moved")
        if request.url.path == "/moved":
            return redirect("https://other.example.org/elsewhere")
        return ok(request)

    async with mock_client(handler, resolver) as client:
        await guarded_get(client, "https://public.example.org/same", headers={"x-api-key": "k"})
    assert seen == {
        "public.example.org/same": "k",
        "public.example.org/moved": "k",
        "other.example.org/elsewhere": None,
    }


async def test_credentials_not_forwarded_after_an_https_to_http_downgrade(
    resolver: FakeResolver,
) -> None:
    """Audit L6: a same-host https → http redirect must not resend the API key."""
    seen: dict[str, str | None] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen[f"{request.url.scheme}:{request.url.path}"] = request.headers.get("x-api-key")
        if request.url.scheme == "https":
            return redirect("http://public.example.org/plain")
        return ok(request)

    async with mock_client(handler, resolver) as client:
        await guarded_get(client, "https://public.example.org/start", headers={"x-api-key": "k"})
    assert seen == {"https:/start": "k", "http:/plain": None}


@pytest.mark.parametrize(
    "content_type",
    ["application/octet-stream", "image/png", "application/javascript", "application/json", ""],
)
async def test_content_type_allowlist(resolver: FakeResolver, content_type: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        headers = {"content-type": content_type} if content_type else {}
        return httpx.Response(200, headers=headers, content=b"data")

    async with mock_client(handler, resolver) as client:
        with pytest.raises(ToolError) as caught:
            await guarded_get(client, "https://public.example.org/x")
    assert caught.value.code == "unsupported_content_type"
    assert caught.value.status is ToolStatus.BLOCKED


async def test_json_allowed_for_api_policy(resolver: FakeResolver) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ok": True})

    policy = api_policy("public.example.org", JSON_CONTENT_TYPES)
    async with mock_client(handler, resolver) as client:
        result = await guarded_get(client, "https://public.example.org/api", policy=policy)
    assert result.media_type == "application/json"


async def test_declared_size_over_cap_is_rejected_before_reading(resolver: FakeResolver) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers=HTML | {"content-length": "999999"}, content=b"x")

    async with mock_client(handler, resolver, FetchPolicy(max_bytes=1000)) as client:
        with pytest.raises(ToolError) as caught:
            await guarded_get(client, "https://public.example.org/")
    assert caught.value.code == "response_too_large"


async def test_streamed_body_is_cut_off(resolver: FakeResolver) -> None:
    produced: list[int] = []

    async def body() -> AsyncIterator[bytes]:
        for index in range(1000):
            produced.append(index)
            yield b"x" * 1024

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers=HTML, content=body())

    async with mock_client(handler, resolver, FetchPolicy(max_bytes=10 * 1024)) as client:
        with pytest.raises(ToolError) as caught:
            await guarded_get(client, "https://public.example.org/")
    assert caught.value.code == "response_too_large"
    assert len(produced) <= 12  # stopped right after the cap, not after 1000 chunks


async def test_default_cap_is_two_megabytes(resolver: FakeResolver) -> None:
    assert DEFAULT_POLICY.max_bytes == 2 * 1024 * 1024
    big = b"a" * (2 * 1024 * 1024 + 1)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "text/plain"}, content=big)

    async with mock_client(handler, resolver) as client:
        with pytest.raises(ToolError) as caught:
            await guarded_get(client, "https://public.example.org/")
    assert caught.value.code == "response_too_large"


async def test_decompressed_size_is_counted(resolver: FakeResolver) -> None:
    bomb = gzip.compress(b"\0" * (5 * 1024 * 1024))
    assert len(bomb) < 10 * 1024

    def handler(request: httpx.Request) -> httpx.Response:
        # An explicit stream is not pre-read by httpx, so the guard's own bounded
        # decoder handles it, exactly as with a network transport.
        return httpx.Response(
            200, headers=HTML | {"content-encoding": "gzip"}, stream=httpx.ByteStream(bomb)
        )

    async with mock_client(handler, resolver, FetchPolicy(max_bytes=64 * 1024)) as client:
        with pytest.raises(ToolError) as caught:
            await guarded_get(client, "https://public.example.org/")
    assert caught.value.code == "response_too_large"


async def test_preloaded_body_is_also_capped(resolver: FakeResolver) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers=HTML, content=b"x" * 2048)

    async with mock_client(handler, resolver, FetchPolicy(max_bytes=1024)) as client:
        with pytest.raises(ToolError) as caught:
            await guarded_get(client, "https://public.example.org/")
    assert caught.value.code == "response_too_large"


async def test_gzip_body_is_decoded(resolver: FakeResolver) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers=HTML | {"content-encoding": "gzip"},
            stream=httpx.ByteStream(gzip.compress(b"<p>z</p>")),
        )

    async with mock_client(handler, resolver) as client:
        result = await guarded_get(client, "https://public.example.org/")
    assert result.content == b"<p>z</p>"
    assert client.headers["accept-encoding"] == "gzip, deflate"


async def test_unknown_content_encoding_is_refused(resolver: FakeResolver) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers=HTML | {"content-encoding": "br"}, content=b"??")

    async with mock_client(handler, resolver) as client:
        with pytest.raises(ToolError) as caught:
            await guarded_get(client, "https://public.example.org/")
    assert caught.value.code == "unsupported_content_encoding"


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (404, "upstream_not_found"),
        (403, "upstream_forbidden"),
        (400, "upstream_bad_request"),
        (429, "rate_limited"),
        (500, "upstream_unavailable"),
        (503, "upstream_unavailable"),
        (304, "upstream_unexpected_status"),
    ],
)
async def test_status_codes_map_to_safe_codes(
    resolver: FakeResolver, status: int, code: str
) -> None:
    async with mock_client(lambda r: httpx.Response(status), resolver) as client:
        with pytest.raises(ToolError) as caught:
            await guarded_get(client, "https://public.example.org/")
    assert caught.value.code == code


async def test_total_deadline(resolver: FakeResolver) -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(5)
        return ok(request)

    async with mock_client(handler, resolver, FetchPolicy(total_timeout=0.05)) as client:
        with pytest.raises(ToolError) as caught:
            await guarded_get(client, "https://public.example.org/")
    assert caught.value.code == "fetch_timeout"
    assert caught.value.status is ToolStatus.TIMEOUT


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (httpx.ConnectTimeout("t"), "fetch_timeout"),
        (httpx.ReadTimeout("t"), "fetch_timeout"),
        (httpx.ConnectError("c"), "fetch_failed"),
        (httpx.RemoteProtocolError("p"), "fetch_failed"),
    ],
)
async def test_transport_errors_map_to_safe_codes(
    resolver: FakeResolver, error: Exception, code: str
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise error

    async with mock_client(handler, resolver) as client:
        with pytest.raises(ToolError) as caught:
            await guarded_get(client, "https://public.example.org/")
    assert caught.value.code == code


def test_decode_body_falls_back() -> None:
    from app.tools.http import FetchResult

    latin = FetchResult(
        "https://x.example.org/", 200, "text/html", "iso-8859-1", "café".encode("latin-1")
    )
    assert decode_body(latin) == "café"
    bogus = FetchResult("https://x.example.org/", 200, "text/html", "no-such-codec", b"plain")
    assert decode_body(bogus) == "plain"


# --- Pinned connections (DNS rebinding) ----------------------------------------------


class _Log:
    def __init__(self) -> None:
        self.connects: list[tuple[str, int]] = []
        self.written = bytearray()
        self.sni: list[str | None] = []


class _RecordingStream(httpcore.AsyncMockStream):
    def __init__(self, buffer: list[bytes], log: _Log) -> None:
        super().__init__(buffer)
        self._log = log

    async def write(self, buffer: bytes, timeout: float | None = None) -> None:  # noqa: ASYNC109
        self._log.written.extend(buffer)

    async def start_tls(
        self,
        ssl_context: ssl.SSLContext,
        server_hostname: str | None = None,
        timeout: float | None = None,  # noqa: ASYNC109
    ) -> httpcore.AsyncNetworkStream:
        self._log.sni.append(server_hostname)
        return self


class _RecordingBackend(httpcore.AsyncNetworkBackend):
    """Socket layer stand-in: records the address it is asked to connect to."""

    def __init__(self, response: bytes) -> None:
        self.response = response
        self.log = _Log()

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,  # noqa: ASYNC109
        local_address: str | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        self.log.connects.append((host, port))
        return _RecordingStream([self.response], self.log)

    async def sleep(self, seconds: float) -> None:
        return None


RAW_OK = b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nContent-Length: 2\r\n\r\nok"


@pytest.mark.parametrize(("scheme", "port"), [("http", 80), ("https", 443)])
async def test_connection_is_pinned_to_validated_ip(
    resolver: FakeResolver, scheme: str, port: int
) -> None:
    backend = _RecordingBackend(RAW_OK)
    async with GuardedAsyncClient(resolver=resolver, network_backend=backend) as client:
        result = await guarded_get(client, f"{scheme}://public.example.org/page")
    assert result.content == b"ok"
    assert backend.log.connects == [(PUBLIC_IP, port)]  # the socket goes to the checked IP
    assert b"Host: public.example.org\r\n" in bytes(backend.log.written)  # original Host header
    if scheme == "https":
        assert backend.log.sni == ["public.example.org"]  # SNI / cert check use the hostname


async def test_dns_rebinding_is_blocked_at_connect_time(resolver: FakeResolver) -> None:
    # First answer (URL pre-check) is public, the second (connect) is loopback.
    resolver.sequence("rebind.example.org", [PUBLIC_IP], ["127.0.0.1"])
    backend = _RecordingBackend(RAW_OK)
    async with GuardedAsyncClient(resolver=resolver, network_backend=backend) as client:
        with pytest.raises(SSRFBlockedError) as caught:
            await guarded_get(client, "http://rebind.example.org/")
    assert caught.value.reason == "address"
    assert resolver.calls == ["rebind.example.org", "rebind.example.org"]
    assert backend.log.connects == []  # no socket was opened


async def test_pinned_backend_rejects_private_answers(resolver: FakeResolver) -> None:
    backend = PinnedNetworkBackend(resolver, inner=_RecordingBackend(RAW_OK))
    for host in ("internal.example.org", "mixed.example.org", "127.0.0.1", "2130706433"):
        with pytest.raises(SSRFBlockedError):
            await backend.connect_tcp(host, 80)
    with pytest.raises(SSRFBlockedError):
        await backend.connect_unix_socket("/var/run/docker.sock")


async def test_pinned_backend_tries_next_validated_address() -> None:
    resolver = FakeResolver({"two.example.org": [PUBLIC_IP, "93.184.216.36"]})

    class FlakyBackend(_RecordingBackend):
        async def connect_tcp(
            self,
            host: str,
            port: int,
            timeout: float | None = None,  # noqa: ASYNC109
            local_address: str | None = None,
            socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
        ) -> httpcore.AsyncNetworkStream:
            self.log.connects.append((host, port))
            if host == PUBLIC_IP:
                raise httpcore.ConnectError("refused")
            return _RecordingStream([self.response], self.log)

    inner = FlakyBackend(RAW_OK)
    stream = await PinnedNetworkBackend(resolver, inner=inner).connect_tcp("two.example.org", 443)
    assert stream is not None
    assert inner.log.connects == [(PUBLIC_IP, 443), ("93.184.216.36", 443)]


async def test_transport_refuses_non_get(resolver: FakeResolver) -> None:
    transport = GuardedTransport(resolver, network_backend=_RecordingBackend(RAW_OK))
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(SSRFBlockedError) as caught:
            await client.post("https://public.example.org/", content=b"x")
    assert caught.value.reason == "method"


async def test_guarded_client_ignores_unguarded_context_client() -> None:
    async with httpx.AsyncClient() as plain, guarded_client(plain) as client:
        assert isinstance(client, GuardedAsyncClient)
        assert client is not plain
    async with GuardedAsyncClient() as guarded, guarded_client(guarded) as own:
        assert own is guarded


async def test_cookies_are_never_stored_or_sent(resolver: FakeResolver) -> None:
    sent: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request.headers.get("cookie"))
        return httpx.Response(
            200, headers=HTML | {"set-cookie": "session=abc; Path=/"}, content=b"<p>x</p>"
        )

    async with mock_client(handler, resolver) as client:
        await guarded_get(client, "https://public.example.org/one")
        await guarded_get(client, "https://public.example.org/two")
        assert len(client.cookies.jar) == 0
    assert sent == [None, None]
