"""SSRF-guarded outbound HTTP GET (docs/security-model.md §7.2).

Every network tool fetches through `guarded_get`, which enforces, per hop:

- scheme `http`/`https` only, no userinfo, ports 80/443 unless a policy
  explicitly allows more, an optional host allowlist (fixed API base URLs);
- every resolved address must be public: loopback, RFC 1918, link-local
  (incl. the 169.254.169.254 metadata service), CGNAT, multicast, reserved,
  documentation and unspecified ranges and their IPv6 equivalents are
  rejected; IPv4-mapped, NAT64 and 6to4 IPv6 addresses are unwrapped and the
  embedded IPv4 address is checked; legacy numeric host forms such as
  `2130706433` or `127.1` are decoded the way the OS resolver would;
- redirects are followed manually (at most 3), each hop re-validated from
  scratch; caller headers (API keys) are dropped when the host changes;
- connect 5 s / total 15 s deadlines, a content-type allowlist checked before
  the body is read, and a streamed size cap that counts *decompressed* bytes
  (gzip/deflate are decoded here with bounded output, other encodings are
  refused).

**DNS rebinding.** The URL check above resolves the host to fail fast, but
the authoritative check happens at connect time: `GuardedTransport` replaces
httpx's connection pool with one whose network backend
(`PinnedNetworkBackend`) resolves the host itself, rejects the connection
unless *every* answer is public, and opens the TCP socket to the validated IP
literal. The OS resolver is never consulted again for that connection, so a
second (rebound) DNS answer cannot redirect the socket. httpcore still uses
the original hostname for the `Host` header, TLS SNI and certificate
verification, and pools connections by hostname. Proxies and environment
settings are ignored (`trust_env=False`).

DNS resolution is injectable (`Resolver`) so tests never touch the network.
"""

from __future__ import annotations

import asyncio
import http.cookiejar
import ipaddress
import re
import socket
import zlib
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

import httpcore
import httpx

from app.tools.base import ToolError, ToolStatus

Resolver = Callable[[str, int], Awaitable[Sequence[str]]]
IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address

USER_AGENT = "Mozilla/5.0 (compatible; ORBIT-Research/0.1)"
MAX_URL_LENGTH = 2000
DEFAULT_MAX_BYTES = 2 * 1024 * 1024
MAX_REDIRECTS = 3

PAGE_CONTENT_TYPES = frozenset(
    {"text/html", "application/xhtml+xml", "text/plain", "application/pdf"}
)
JSON_CONTENT_TYPES = frozenset({"application/json"})
FEED_CONTENT_TYPES = frozenset({"application/atom+xml", "application/xml", "text/xml"})

_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
_HOSTNAME = re.compile(r"^[a-z0-9_](?:[a-z0-9_-]{0,62})(?:\.[a-z0-9_](?:[a-z0-9_-]{0,62}))*$")
_BLOCKED_HOSTNAMES = frozenset({"localhost", "localhost.localdomain", "metadata.google.internal"})
_BLOCKED_SUFFIXES = (".localhost", ".local", ".internal", ".home.arpa", ".lan")
_CHARSET = re.compile(r"charset\s*=\s*[\"']?([\w.:-]+)", re.IGNORECASE)

_BLOCKED_V4 = tuple(
    ipaddress.IPv4Network(net)
    for net in (
        "0.0.0.0/8",
        "10.0.0.0/8",
        "100.64.0.0/10",
        "127.0.0.0/8",
        "169.254.0.0/16",
        "172.16.0.0/12",
        "192.0.0.0/24",
        "192.0.2.0/24",
        "192.88.99.0/24",
        "192.168.0.0/16",
        "198.18.0.0/15",
        "198.51.100.0/24",
        "203.0.113.0/24",
        "224.0.0.0/4",
        "240.0.0.0/4",
    )
)
_BLOCKED_V6 = tuple(
    ipaddress.IPv6Network(net)
    for net in (
        "::/96",  # unspecified, loopback and deprecated IPv4-compatible addresses
        "100::/64",
        "2001::/23",  # IETF protocol assignments, incl. Teredo
        "2001:db8::/32",
        "fc00::/7",
        "fe80::/10",
        "fec0::/10",
        "ff00::/8",
    )
)
_NAT64 = ipaddress.IPv6Network("64:ff9b::/96")


class SSRFBlockedError(ToolError):
    """A URL or address violates the outbound policy. `reason` is a fixed token."""

    def __init__(self, reason: str) -> None:
        super().__init__("ssrf_blocked", ToolStatus.BLOCKED)
        self.reason = reason


@dataclass(frozen=True)
class FetchPolicy:
    allowed_content_types: frozenset[str] = PAGE_CONTENT_TYPES
    allowed_ports: frozenset[int] = frozenset({80, 443})
    allowed_hosts: frozenset[str] | None = None  # e.g. the fixed host of a search API
    max_redirects: int = MAX_REDIRECTS
    max_bytes: int = DEFAULT_MAX_BYTES
    connect_timeout: float = 5.0
    total_timeout: float = 15.0

    def __post_init__(self) -> None:
        if not 0 <= self.max_redirects <= MAX_REDIRECTS:
            raise ValueError("max_redirects must be between 0 and 3")
        if self.max_bytes <= 0 or self.connect_timeout <= 0 or self.total_timeout <= 0:
            raise ValueError("limits must be positive")
        if any(not 0 < port < 65536 for port in self.allowed_ports):
            raise ValueError("invalid port")


DEFAULT_POLICY = FetchPolicy()


def api_policy(host: str, content_types: frozenset[str]) -> FetchPolicy:
    """Policy for a search/academic API: only its fixed host and response types."""
    return FetchPolicy(allowed_content_types=content_types, allowed_hosts=frozenset({host}))


@dataclass(frozen=True)
class FetchResult:
    url: str  # final URL after redirects
    status_code: int
    media_type: str
    charset: str | None
    content: bytes
    redirects: tuple[str, ...] = field(default=())


# --- Address policy ---------------------------------------------------------------


def _embedded_ipv4(address: ipaddress.IPv6Address) -> ipaddress.IPv4Address | None:
    if address.ipv4_mapped is not None:
        return address.ipv4_mapped
    if address in _NAT64:
        return ipaddress.IPv4Address(int(address) & 0xFFFFFFFF)
    return address.sixtofour


def is_public_address(address: IPAddress) -> bool:
    """True only for globally routable unicast addresses."""
    if isinstance(address, ipaddress.IPv6Address):
        address = ipaddress.IPv6Address(int(address))  # drop any zone id
        embedded = _embedded_ipv4(address)
        if embedded is not None:
            return is_public_address(embedded)
        blocked: Iterable[ipaddress.IPv4Network | ipaddress.IPv6Network] = _BLOCKED_V6
    else:
        blocked = _BLOCKED_V4
    if (
        address.is_multicast
        or address.is_unspecified
        or address.is_loopback
        or address.is_link_local
        or address.is_reserved
        or address.is_private
        or not address.is_global
    ):
        return False
    return not any(address in network for network in blocked)


def parse_ip_literal(host: str) -> IPAddress | None:
    """The IP a host string denotes, including legacy IPv4 forms; None for names."""
    candidate = host.strip().strip("[]")
    if "%" in candidate:  # IPv6 zone id, possibly percent-encoded as %25
        candidate = candidate.split("%", 1)[0]
    try:
        return ipaddress.ip_address(candidate)
    except ValueError:
        pass
    if ":" in candidate or not candidate or not candidate[0].isdigit():
        return None
    try:  # `127.1`, `0x7f.0.0.1`, `2130706433`: what inet_aton (and the resolver) accept
        return ipaddress.IPv4Address(socket.inet_aton(candidate))
    except OSError:
        return None


async def system_resolver(host: str, port: int) -> list[str]:
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)
    return [str(info[4][0]) for info in infos]


async def resolve_public(
    host: str, port: int, resolver: Resolver, *, dns_timeout: float
) -> list[str]:
    """Resolve `host`; every answer must be public. Returns validated IP literals."""
    literal = parse_ip_literal(host)
    if literal is not None:
        if not is_public_address(literal):
            raise SSRFBlockedError("address")
        return [str(literal)]
    try:
        async with asyncio.timeout(dns_timeout):
            answers = await resolver(host, port)
    except TimeoutError:
        raise ToolError("dns_timeout", ToolStatus.TIMEOUT) from None
    except OSError:
        raise ToolError("dns_resolution_failed") from None
    addresses: list[str] = []
    for answer in answers:
        try:
            address = ipaddress.ip_address(str(answer).split("%", 1)[0])
        except ValueError:
            raise SSRFBlockedError("address") from None
        if not is_public_address(address):
            raise SSRFBlockedError("address")
        if str(address) not in addresses:
            addresses.append(str(address))
    if not addresses:
        raise ToolError("dns_resolution_failed")
    return addresses


# --- URL policy -------------------------------------------------------------------


def _plausible_public_hostname(name: str) -> bool:
    """Multi-label DNS name that is not a well-known local or internal name."""
    if not _HOSTNAME.fullmatch(name) or "." not in name:
        return False
    return name not in _BLOCKED_HOSTNAMES and not name.endswith(_BLOCKED_SUFFIXES)


@dataclass(frozen=True)
class Target:
    url: httpx.URL
    host: str  # ASCII (IDNA) host as sent in the Host header
    port: int


def check_url(url: str | httpx.URL, policy: FetchPolicy = DEFAULT_POLICY) -> Target:
    """Syntactic checks (no DNS): scheme, userinfo, port, host form and allowlist."""
    if isinstance(url, str):
        url = url.strip()
        if not url or len(url) > MAX_URL_LENGTH:
            raise ToolError("invalid_url", ToolStatus.BLOCKED)
        try:
            parsed = httpx.URL(url)
        except (httpx.InvalidURL, ValueError, TypeError):
            raise ToolError("invalid_url", ToolStatus.BLOCKED) from None
    else:
        parsed = url
    if parsed.scheme not in ("http", "https"):
        raise SSRFBlockedError("scheme")
    if parsed.userinfo:
        raise SSRFBlockedError("userinfo")
    try:
        host = parsed.raw_host.decode("ascii")
    except UnicodeDecodeError:
        raise ToolError("invalid_url", ToolStatus.BLOCKED) from None
    if not host:
        raise ToolError("invalid_url", ToolStatus.BLOCKED)
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    if port not in policy.allowed_ports:
        raise SSRFBlockedError("port")

    name = host.lower().rstrip(".")
    literal = parse_ip_literal(name)
    if literal is not None:
        if not is_public_address(literal):
            raise SSRFBlockedError("address")
    elif not _plausible_public_hostname(name):
        raise SSRFBlockedError("host")
    if policy.allowed_hosts is not None and name not in policy.allowed_hosts:
        raise SSRFBlockedError("host_not_allowed")
    return Target(parsed, host, port)


# --- Pinned connections (DNS-rebinding defence) ------------------------------------


class PinnedNetworkBackend(httpcore.AsyncNetworkBackend):
    """Resolves and validates at connect time, then connects to the validated IP."""

    def __init__(
        self,
        resolver: Resolver,
        *,
        inner: httpcore.AsyncNetworkBackend | None = None,
        dns_timeout: float = 5.0,
    ) -> None:
        self._resolver = resolver
        self._inner = inner if inner is not None else httpcore.AnyIOBackend()
        self._dns_timeout = dns_timeout

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,  # noqa: ASYNC109 - httpcore's backend interface
        local_address: str | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        addresses = await resolve_public(
            host, port, self._resolver, dns_timeout=timeout or self._dns_timeout
        )
        failure: Exception = httpcore.ConnectError("no address")
        for address in addresses[:4]:
            try:
                return await self._inner.connect_tcp(
                    address,
                    port,
                    timeout=timeout,
                    local_address=local_address,
                    socket_options=socket_options,
                )
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as exc:
                failure = exc
        raise failure

    async def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,  # noqa: ASYNC109 - httpcore's backend interface
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        raise SSRFBlockedError("unix_socket")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


class GuardedTransport(httpx.AsyncHTTPTransport):
    """httpx transport whose connections are pinned to validated public IPs.

    httpx does not expose httpcore's `network_backend`, so the pool built by
    the parent constructor is replaced. The type check below makes an httpx
    upgrade that changes this internal fail loudly instead of silently
    falling back to unpinned connections (a test also asserts the pinning).
    """

    def __init__(
        self,
        resolver: Resolver = system_resolver,
        *,
        network_backend: httpcore.AsyncNetworkBackend | None = None,
        dns_timeout: float = 5.0,
        limits: httpx.Limits | None = None,
    ) -> None:
        super().__init__(trust_env=False, retries=0)
        if type(self._pool) is not httpcore.AsyncConnectionPool:
            raise RuntimeError("unsupported httpx transport internals; refusing unpinned client")
        limits = limits or httpx.Limits(max_connections=20, max_keepalive_connections=10)
        self._pool = httpcore.AsyncConnectionPool(
            ssl_context=httpx.create_ssl_context(trust_env=False),
            max_connections=limits.max_connections,
            max_keepalive_connections=limits.max_keepalive_connections,
            keepalive_expiry=limits.keepalive_expiry,
            http1=True,
            http2=False,
            retries=0,
            network_backend=PinnedNetworkBackend(
                resolver, inner=network_backend, dns_timeout=dns_timeout
            ),
        )

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if request.method != "GET":
            raise SSRFBlockedError("method")
        if request.url.scheme not in ("http", "https"):
            raise SSRFBlockedError("scheme")
        if request.url.userinfo:
            raise SSRFBlockedError("userinfo")
        return await super().handle_async_request(request)


class GuardedAsyncClient(httpx.AsyncClient):
    """The only client network tools fetch with.

    Cookies are never stored or sent (the jar's policy allows no domain), so a
    client shared across tasks or workspaces cannot carry state between them.
    `transport` replaces the pinned transport and exists for tests
    (`httpx.MockTransport`); `network_backend` swaps the socket layer below
    the pinned backend, also for tests.
    """

    def __init__(
        self,
        *,
        resolver: Resolver = system_resolver,
        policy: FetchPolicy = DEFAULT_POLICY,
        transport: httpx.AsyncBaseTransport | None = None,
        network_backend: httpcore.AsyncNetworkBackend | None = None,
    ) -> None:
        super().__init__(
            transport=transport
            or GuardedTransport(
                resolver, network_backend=network_backend, dns_timeout=policy.connect_timeout
            ),
            follow_redirects=False,
            trust_env=False,
            cookies=http.cookiejar.CookieJar(
                http.cookiejar.DefaultCookiePolicy(allowed_domains=[])
            ),
            timeout=httpx.Timeout(policy.total_timeout, connect=policy.connect_timeout),
            headers={
                "User-Agent": USER_AGENT,
                "Accept-Encoding": "gzip, deflate",
            },
        )
        self.resolver = resolver
        self.policy = policy


@asynccontextmanager
async def guarded_client(
    candidate: httpx.AsyncClient | None, *, resolver: Resolver | None = None
) -> AsyncIterator[GuardedAsyncClient]:
    """Use the context's client only if it is guarded; otherwise open one for the call."""
    if isinstance(candidate, GuardedAsyncClient):
        yield candidate
        return
    async with GuardedAsyncClient(resolver=resolver or system_resolver) as client:
        yield client


# --- Fetching ---------------------------------------------------------------------


def status_error(status_code: int) -> ToolError:
    """Safe error code for a non-success upstream status."""
    if status_code == 429:
        return ToolError("rate_limited")
    if status_code >= 500:
        return ToolError("upstream_unavailable")
    if status_code in (401, 403):
        return ToolError("upstream_forbidden")
    if status_code in (404, 410):
        return ToolError("upstream_not_found")
    if 400 <= status_code < 500:
        return ToolError("upstream_bad_request")
    return ToolError("upstream_unexpected_status")


def _media_type(header: str | None) -> tuple[str, str | None]:
    if not header:
        return "", None
    media_type = header.split(";", 1)[0].strip().lower()
    match = _CHARSET.search(header)
    return media_type, match.group(1).lower() if match else None


class _BoundedDecoder:
    """Decodes gzip/deflate without ever producing more than `limit` bytes."""

    def __init__(self, encoding: str, limit: int) -> None:
        self._limit = limit
        self._buffer = bytearray()
        enc = encoding.strip().lower()
        if enc in ("", "identity"):
            self._zlib: zlib._Decompress | None = None
        elif enc in ("gzip", "x-gzip"):
            self._zlib = zlib.decompressobj(16 + zlib.MAX_WBITS)
        elif enc == "deflate":
            self._zlib = zlib.decompressobj(zlib.MAX_WBITS)
        else:
            raise ToolError("unsupported_content_encoding", ToolStatus.BLOCKED)

    def _append(self, data: bytes) -> None:
        self._buffer.extend(data)
        if len(self._buffer) > self._limit:
            raise ToolError("response_too_large", ToolStatus.BLOCKED)

    def _room(self) -> int:
        return self._limit + 1 - len(self._buffer)  # always >= 1 (0 would mean "unbounded")

    def feed(self, chunk: bytes) -> None:
        if self._zlib is None:
            self._append(chunk)
            return
        try:
            self._append(self._zlib.decompress(chunk, self._room()))
            while self._zlib.unconsumed_tail:
                self._append(self._zlib.decompress(self._zlib.unconsumed_tail, self._room()))
        except zlib.error:
            raise ToolError("upstream_invalid_response") from None

    def finish(self) -> bytes:
        if self._zlib is not None:
            try:
                self._append(self._zlib.flush(self._room()))
            except zlib.error:
                raise ToolError("upstream_invalid_response") from None
        return bytes(self._buffer)


async def _read_body(response: httpx.Response, limit: int) -> bytes:
    declared = response.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > limit:
        raise ToolError("response_too_large", ToolStatus.BLOCKED)
    decoder = _BoundedDecoder(response.headers.get("content-encoding", ""), limit)
    if response.is_stream_consumed:
        # Already decoded into memory by an in-process transport (httpx.MockTransport
        # with `content=`); network transports always stream and take the path below.
        if len(response.content) > limit:
            raise ToolError("response_too_large", ToolStatus.BLOCKED)
        return response.content
    received = 0
    async for chunk in response.aiter_raw():
        received += len(chunk)
        if received > limit:
            raise ToolError("response_too_large", ToolStatus.BLOCKED)
        decoder.feed(chunk)
    return decoder.finish()


async def guarded_get(
    client: GuardedAsyncClient,
    url: str,
    *,
    policy: FetchPolicy | None = None,
    params: Mapping[str, str] | None = None,
    headers: Mapping[str, str] | None = None,
) -> FetchResult:
    """GET `url` under `policy`. Raises `ToolError` with a safe code on any failure."""
    policy = policy or client.policy
    try:
        current = httpx.URL(url.strip(), params=dict(params) if params else None)
    except (httpx.InvalidURL, ValueError, TypeError):
        raise ToolError("invalid_url", ToolStatus.BLOCKED) from None
    hop_headers = dict(headers or {})
    redirects: list[str] = []
    try:
        async with asyncio.timeout(policy.total_timeout):
            for hop in range(policy.max_redirects + 1):
                target = check_url(current, policy)
                # Fail fast; the pinned transport re-resolves and re-checks at connect time.
                await resolve_public(
                    target.host, target.port, client.resolver, dns_timeout=policy.connect_timeout
                )
                request = client.build_request("GET", target.url, headers=hop_headers)
                response = await client.send(request, stream=True)
                try:
                    if response.status_code in _REDIRECT_STATUSES:
                        location = response.headers.get("location")
                        if not location:
                            raise ToolError("redirect_invalid", ToolStatus.BLOCKED)
                        if hop >= policy.max_redirects:
                            raise ToolError("too_many_redirects", ToolStatus.BLOCKED)
                        try:
                            following = target.url.join(location)
                        except (httpx.InvalidURL, ValueError):
                            raise ToolError("redirect_invalid", ToolStatus.BLOCKED) from None
                        if following.raw_host.lower() != target.url.raw_host.lower() or (
                            target.url.scheme == "https" and following.scheme != "https"
                        ):
                            # Never forward credentials to another host, or in cleartext
                            # after an https → http downgrade on the same host.
                            hop_headers = {}
                        redirects.append(str(following))
                        current = following
                        continue
                    if not 200 <= response.status_code < 300:
                        raise status_error(response.status_code)
                    media_type, charset = _media_type(response.headers.get("content-type"))
                    if media_type not in policy.allowed_content_types:
                        raise ToolError("unsupported_content_type", ToolStatus.BLOCKED)
                    body = await _read_body(response, policy.max_bytes)
                    return FetchResult(
                        url=str(target.url),
                        status_code=response.status_code,
                        media_type=media_type,
                        charset=charset,
                        content=body,
                        redirects=tuple(redirects),
                    )
                finally:
                    await response.aclose()
    except TimeoutError:
        raise ToolError("fetch_timeout", ToolStatus.TIMEOUT) from None
    except httpx.TimeoutException:
        raise ToolError("fetch_timeout", ToolStatus.TIMEOUT) from None
    except httpx.InvalidURL:
        raise ToolError("invalid_url", ToolStatus.BLOCKED) from None
    except (httpx.HTTPError, httpx.StreamError):
        raise ToolError("fetch_failed") from None
    raise ToolError("too_many_redirects", ToolStatus.BLOCKED)  # pragma: no cover


def decode_body(result: FetchResult) -> str:
    """Body as text using the declared charset, falling back to UTF-8."""
    for encoding in (result.charset, "utf-8"):
        if not encoding:
            continue
        try:
            return result.content.decode(encoding)
        except (LookupError, UnicodeDecodeError):
            continue
    return result.content.decode("utf-8", errors="replace")
