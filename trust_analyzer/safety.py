"""Outbound request safety: URL validation, DNS pinning and bounded fetching.

Every outbound request goes through ``safe_fetch``:

1. The URL is validated (scheme, port, no credentials, no obvious special host).
2. The host is resolved and every address must be public (blocks 127/8, 10/8,
   169.254/16, ::1, fc00::/7 and the cloud metadata addresses).
3. The connection is made straight to a validated address (the hostname is not
   resolved a second time), while the Host header, TLS SNI and certificate
   check keep using the real hostname, so a second DNS answer cannot redirect
   the connection into the internal network (DNS rebinding).
4. Redirects are followed by hand, one hop at a time, so each new host is
   validated and pinned again.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
import zlib
from dataclasses import dataclass, field
from urllib.parse import urlparse, urlsplit

import httpx

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/125.0 Safari/537.36 TrustAnalyzer/2.0"
)

MAX_REDIRECTS = 6
MAX_BYTES = 1_500_000
HOP_DEADLINE = 20.0  # seconds for one hop, headers and body; the httpx timeouts only bound each read
ALLOWED_PORTS = {None, 80, 443}
BLOCKED_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "ip6-localhost",
    "metadata.google.internal",
    "metadata",
    "instance-data",
}
# Addresses that must never be reached, regardless of how they were resolved.
EXTRA_BLOCKED_NETS = [ipaddress.ip_network("100.100.100.200/32")]

# Multi-tenant hosts where each subdomain belongs to a different customer, so the
# tenant label is part of the registrable domain (evil.vercel.app, not vercel.app).
# ponytail: hand-maintained list (and a two-level ccTLD heuristic below); swap for
# the Public Suffix List if coverage matters.
SHARED_HOSTING_SUFFIXES = frozenset({
    "vercel.app", "netlify.app", "github.io", "pages.dev", "web.app", "firebaseapp.com",
    "herokuapp.com", "blogspot.com", "workers.dev", "onrender.com", "glitch.me",
    "weebly.com", "wixsite.com", "godaddysites.com", "azurewebsites.net",
    "cloudfront.net", "s3.amazonaws.com", "r2.dev",
})


class UnsafeUrl(ValueError):
    """The URL was rejected before any connection was made."""


@dataclass
class Hop:
    url: str
    status: int
    location: str | None = None
    note: str = ""

    def as_dict(self) -> dict:
        return {"url": self.url, "status": self.status, "location": self.location, "note": self.note}


@dataclass
class FetchResult:
    url: str
    final_url: str
    status: int
    headers: dict[str, str] = field(default_factory=dict)
    body: str = ""
    content_type: str = ""
    hops: list[Hop] = field(default_factory=list)
    resolved_ip: str = ""
    error: str | None = None
    error_kind: str = ""  # blocked | dns | network | timeout | http

    def as_dict(self) -> dict:
        return {
            "url": self.url,
            "final_url": self.final_url,
            "status": self.status,
            "content_type": self.content_type,
            "resolved_ip": self.resolved_ip,
            "error": self.error,
            "error_kind": self.error_kind,
            "hops": [h.as_dict() for h in self.hops],
        }


def is_ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host.strip("[]"))
        return True
    except ValueError:
        return False


def ip_is_public(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    if any(addr in net for net in EXTRA_BLOCKED_NETS):
        return False
    return addr.is_global and not (addr.is_multicast or addr.is_reserved or addr.is_unspecified)


def validate_url(raw: str) -> str:
    """Normalise and validate a URL. Raises UnsafeUrl for anything we refuse to fetch."""
    raw = (raw or "").strip()
    if not raw:
        raise UnsafeUrl("Empty URL")
    if len(raw) > 2048:
        raise UnsafeUrl("URL is longer than 2048 characters")
    if not raw.lower().startswith(("http://", "https://")):
        raw = "https://" + raw
    try:
        parts = urlsplit(raw)
        wire = httpx.URL(raw)  # the parser that builds the request: reject what it rejects
        wire.host  # decoding the IDNA host is where a bad xn-- label raises
    except (ValueError, httpx.InvalidURL) as exc:  # idna errors are ValueErrors
        raise UnsafeUrl("URL could not be parsed") from exc
    if parts.scheme not in {"http", "https"}:
        raise UnsafeUrl(f"Only http and https URLs can be scanned, not {parts.scheme!r}")
    if parts.username or parts.password:
        raise UnsafeUrl("URLs containing embedded credentials are not scanned")
    host = (parts.hostname or "").strip().rstrip(".")
    if not host:
        raise UnsafeUrl("URL has no hostname")
    if host.lower() in BLOCKED_HOSTNAMES or host.lower().endswith((".local", ".internal", ".home.arpa")):
        raise UnsafeUrl(f"Refusing to scan internal host {host!r}")
    try:
        port = parts.port
    except ValueError as exc:
        raise UnsafeUrl("URL has an invalid port") from exc
    if port not in ALLOWED_PORTS:
        raise UnsafeUrl(f"Port {port} is not allowed; only 80 and 443 are scanned")
    if is_ip_literal(host) and not ip_is_public(host.strip("[]")):
        raise UnsafeUrl(f"Refusing to scan private or reserved address {host}")
    if "." not in host and not is_ip_literal(host):
        raise UnsafeUrl(f"{host!r} is not a public domain name")
    if (parts.hostname or "").endswith("."):
        # No certificate names "example.com.", so fetch the fully-qualified name without its dot.
        return str(wire.copy_with(host=host))
    return raw


def _wire_host(url: str) -> str:
    """The ASCII host httpx sends as Host and SNI (IDNA 2008), so DNS resolves that same name."""
    return httpx.URL(url).raw_host.decode("ascii")


async def resolve_public_ips(host: str) -> list[str]:
    """Resolve a host, rejecting it entirely if any answer is non-public."""
    if is_ip_literal(host):
        ip = host.strip("[]")
        if not ip_is_public(ip):
            raise UnsafeUrl(f"Refusing to scan private or reserved address {ip}")
        return [ip]
    loop = asyncio.get_running_loop()
    try:
        infos = await asyncio.wait_for(
            loop.getaddrinfo(host, None, type=socket.SOCK_STREAM), timeout=8
        )
    except (TimeoutError, socket.gaierror, OSError, UnicodeError) as exc:  # UnicodeError: a label DNS cannot encode
        raise UnsafeUrl(f"DNS lookup for {host} failed") from exc
    ips = sorted({info[4][0] for info in infos})
    if not ips:
        raise UnsafeUrl(f"DNS lookup for {host} returned no addresses")
    private = [ip for ip in ips if not ip_is_public(ip)]
    if private:
        raise UnsafeUrl(
            f"{host} resolves to a non-public address ({private[0]}); blocking to prevent SSRF"
        )
    return ips


REDIRECT_STATUSES = {301, 302, 303, 307, 308}


class _PinnedTransport(httpx.AsyncHTTPTransport):
    """Connects to ``ip`` instead of resolving the request host again.

    The Host header was already built from the real URL; TLS SNI and certificate
    verification stay bound to the real hostname through ``sni_hostname``.
    """

    ip = ""

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        pinned = httpx.Request(
            request.method,
            request.url.copy_with(host=self.ip),  # httpx brackets IPv6 literals
            headers=request.headers,
            stream=request.stream,
            extensions={**request.extensions, "sni_hostname": request.url.raw_host.decode("ascii")},
        )
        return await super().handle_async_request(pinned)


def _is_redirect(response: httpx.Response) -> bool:
    return response.status_code in REDIRECT_STATUSES and bool(response.headers.get("location"))


async def _request_once(
    client: httpx.AsyncClient, transport: _PinnedTransport, url: str, ips: list[str], max_bytes: int
) -> tuple[httpx.Response, str]:
    """One hop: returns the closed response and its body (empty for redirects)."""
    candidates = sorted(ips, key=lambda ip: ":" in ip)  # IPv4 first
    for ip in candidates:
        transport.ip = ip
        try:
            response = await client.send(client.build_request("GET", url), stream=True)
        except (httpx.ConnectError, httpx.ConnectTimeout):
            if ip == candidates[-1]:
                raise
            continue
        try:
            body = "" if _is_redirect(response) else await _read_limited(response, max_bytes)
        finally:
            await response.aclose()
        return response, body
    raise httpx.ConnectError(f"No address to connect to for {url}")


async def safe_fetch(
    raw_url: str,
    *,
    max_redirects: int = MAX_REDIRECTS,
    max_bytes: int = MAX_BYTES,
    accept: str = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
) -> FetchResult:
    """Fetch a URL following redirects manually, validating every hop."""
    hops: list[Hop] = []
    result = FetchResult(url=raw_url, final_url=raw_url, status=0, hops=hops)

    try:
        current = validate_url(raw_url)
        ips = await resolve_public_ips(_wire_host(current))
        result.resolved_ip = ips[0]
    except UnsafeUrl as exc:
        result.error = str(exc)
        result.error_kind = "blocked"
        return result

    # Connection: close so a connection authenticated for one hostname is never
    # reused for another hostname that happens to share the pinned IP.
    # Accept-Encoding: only gzip, which _read_limited inflates itself up to the byte cap.
    headers = {"User-Agent": USER_AGENT, "Accept": accept, "Accept-Language": "en-US,en;q=0.9",
               "Accept-Encoding": "gzip", "Connection": "close"}
    timeout = httpx.Timeout(12.0, connect=8.0)
    transport = _PinnedTransport()

    async with httpx.AsyncClient(
        headers=headers, timeout=timeout, follow_redirects=False, transport=transport
    ) as client:
        for _ in range(max_redirects + 1):
            try:
                async with asyncio.timeout(HOP_DEADLINE):
                    response, body = await _request_once(client, transport, current, ips, max_bytes)
            except (httpx.TimeoutException, TimeoutError) as exc:
                result.error = f"Timed out contacting {urlparse(current).hostname}: {exc.__class__.__name__}"
                result.error_kind = "timeout"
                result.final_url = current
                return result
            except ValueError:
                # httpx parses Location itself while sending, and lets a bad xn-- label escape as an idna error.
                result.error = f"Redirect from {current} was blocked: the Location header is not a usable URL"
                result.error_kind = "blocked"
                result.final_url = current
                return result
            except (httpx.HTTPError, OSError) as exc:
                result.error = f"Connection to {urlparse(current).hostname} failed: {exc.__class__.__name__}"
                result.error_kind = "network"
                result.final_url = current
                return result

            location = response.headers.get("location")
            hops.append(Hop(url=current, status=response.status_code, location=location))
            result.status = response.status_code
            result.headers = {k.lower(): v for k, v in response.headers.items()}
            result.content_type = response.headers.get("content-type", "")
            result.final_url = current

            if _is_redirect(response):
                try:
                    target = validate_url(str(httpx.URL(current).join(location)))
                    new_ips = await resolve_public_ips(_wire_host(target))
                except (ValueError, httpx.InvalidURL) as exc:  # UnsafeUrl, or a Location that is not a URL
                    hops[-1].note = f"redirect blocked: {exc}"
                    result.error = f"Redirect from {current} was blocked: {exc}"
                    result.error_kind = "blocked"
                    return result
                hops[-1].location = target
                current, ips = target, new_ips
                result.resolved_ip = new_ips[0]
                continue

            result.body = body
            return result

    result.error = "Too many redirects"
    result.error_kind = "network"
    return result


async def _read_limited(response: httpx.Response, max_bytes: int) -> str:
    """At most ``max_bytes`` off the wire and at most ``max_bytes`` after inflating.

    The body is read raw: httpx's own decoders inflate a whole chunk before any
    size check can run, so a few KB of brotli or gzip could allocate gigabytes.
    """
    encoding = response.headers.get("content-encoding", "identity").strip().lower()
    if encoding not in {"", "identity", "gzip", "x-gzip", "deflate"}:
        raise httpx.DecodingError(f"Unrequested Content-Encoding {encoding!r}")
    chunks: list[bytes] = []
    size = 0
    async for chunk in response.aiter_raw():
        chunks.append(chunk)
        size += len(chunk)
        if size >= max_bytes:
            break
    data = b"".join(chunks)[:max_bytes]
    if encoding not in {"", "identity"}:
        try:
            data = zlib.decompressobj(wbits=47).decompress(data, max_bytes)  # 47: gzip or zlib header
        except zlib.error as exc:
            raise httpx.DecodingError(f"Bad {encoding} body") from exc
    charset = response.encoding or "utf-8"
    try:
        return data.decode(charset, errors="replace")
    except LookupError:
        return data.decode("utf-8", errors="replace")


def registrable_domain(host: str) -> str:
    """Good-enough eTLD+1 (no public suffix list dependency)."""
    host = (host or "").lower().strip().rstrip(".")
    if not host or is_ip_literal(host):
        return host
    parts = host.split(".")
    if len(parts) <= 2:
        return host
    for size in (3, 2):
        if len(parts) > size and ".".join(parts[-size:]) in SHARED_HOSTING_SUFFIXES:
            return ".".join(parts[-size - 1:])
    two_level = {"co", "com", "net", "org", "gov", "ac", "edu", "or", "ne", "go"}
    if parts[-2] in two_level and len(parts[-1]) == 2:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])
