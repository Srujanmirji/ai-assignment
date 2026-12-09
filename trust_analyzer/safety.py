"""Outbound request safety: URL validation, DNS pinning and bounded fetching.

Every outbound request goes through ``safe_fetch``:

1. The URL is validated (scheme, port, no credentials, no obvious special host).
2. The host is resolved and every address must be public (blocks 127/8, 10/8,
   169.254/16, ::1, fc00::/7 and the cloud metadata addresses).
3. The validated addresses are pinned for the duration of the request by
   replacing ``socket.getaddrinfo`` under a lock, so a second DNS answer cannot
   redirect the connection into the internal network (DNS rebinding).
4. Redirects are followed by hand, one hop at a time, so each new host is
   validated and pinned again.
"""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import socket
from dataclasses import dataclass, field
from urllib.parse import urlparse, urlsplit

import httpx

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/125.0 Safari/537.36 TrustAnalyzer/2.0"
)

MAX_REDIRECTS = 6
MAX_BYTES = 1_500_000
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

_PIN_LOCK = asyncio.Lock()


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
    parts = urlsplit(raw)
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
    return raw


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
    except (socket.gaierror, asyncio.TimeoutError, OSError) as exc:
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


@contextlib.asynccontextmanager
async def pinned_dns(host: str, ips: list[str]):
    """Force name resolution for ``host`` to ``ips`` while the request runs."""
    async with _PIN_LOCK:
        original = socket.getaddrinfo
        wanted = host.strip().lower()
        port_addresses = [(ip, 0) for ip in ips]

        def patched(h, port, *args, **kwargs):  # noqa: ANN001, ANN002, ANN003
            if isinstance(h, (bytes, bytearray)):
                h = h.decode()
            if isinstance(h, str) and h.strip().lower() == wanted:
                family = kwargs.get("family") or (args[0] if args else 0)
                results = []
                for ip, _ in port_addresses:
                    is_v6 = ":" in ip
                    if family not in (0, socket.AF_UNSPEC, socket.AF_INET6 if is_v6 else socket.AF_INET):
                        continue
                    sockaddr = (ip, port, 0, 0) if is_v6 else (ip, port)
                    results.append((socket.AF_INET6 if is_v6 else socket.AF_INET, socket.SOCK_STREAM, 6, "", sockaddr))
                if results:
                    return results
            return original(h, port, *args, **kwargs)

        socket.getaddrinfo = patched  # type: ignore[assignment]
        try:
            yield
        finally:
            socket.getaddrinfo = original  # type: ignore[assignment]


async def _request_once(client: httpx.AsyncClient, url: str, ips: list[str]) -> httpx.Response:
    host = (urlparse(url).hostname or "").lower()
    async with pinned_dns(host, ips):
        return await client.get(url, follow_redirects=False)


async def safe_fetch(
    raw_url: str,
    *,
    max_redirects: int = MAX_REDIRECTS,
    max_bytes: int = MAX_BYTES,
    accept: str = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
) -> FetchResult:
    """Fetch a URL following redirects manually, validating every hop."""
    hops: list[Hop] = []
    result = FetchResult(url=raw_url, final_url=raw_url, status=0)

    try:
        current = validate_url(raw_url)
        ips = await resolve_public_ips(urlparse(current).hostname or "")
        result.resolved_ip = ips[0]
    except UnsafeUrl as exc:
        result.error = str(exc)
        result.error_kind = "blocked"
        return result

    headers = {"User-Agent": USER_AGENT, "Accept": accept, "Accept-Language": "en-US,en;q=0.9"}
    timeout = httpx.Timeout(12.0, connect=8.0)

    async with httpx.AsyncClient(headers=headers, timeout=timeout, follow_redirects=False) as client:
        for _ in range(max_redirects + 1):
            try:
                response = await _request_once(client, current, ips)
            except httpx.TimeoutException as exc:
                result.error = f"Timed out contacting {urlparse(current).hostname}: {exc.__class__.__name__}"
                result.error_kind = "timeout"
                result.final_url = current
                return result
            except (httpx.HTTPError, OSError) as exc:
                result.error = f"Connection to {urlparse(current).hostname} failed: {exc.__class__.__name__}"
                result.error_kind = "network"
                result.final_url = current
                return result

            location = response.headers.get("location")
            hops.append(Hop(url=current, status=response.status_code,
                            location=httpx.URL(current).join(location).__str__() if location else None))
            result.status = response.status_code
            result.headers = {k.lower(): v for k, v in response.headers.items()}
            result.content_type = response.headers.get("content-type", "")
            result.final_url = current

            if response.status_code in {301, 302, 303, 307, 308} and location:
                target = str(httpx.URL(current).join(location))
                try:
                    target = validate_url(target)
                    new_ips = await resolve_public_ips(urlparse(target).hostname or "")
                except UnsafeUrl as exc:
                    hops[-1].note = f"redirect blocked: {exc}"
                    result.error = f"Redirect from {current} was blocked: {exc}"
                    result.error_kind = "blocked"
                    return result
                hops[-1].location = target
                current, ips = target, new_ips
                result.resolved_ip = new_ips[0]
                continue

            raw = await _read_limited(response, max_bytes)
            result.body = raw
            return result

    result.error = "Too many redirects"
    result.error_kind = "network"
    return result


async def _read_limited(response: httpx.Response, max_bytes: int) -> str:
    chunks: list[bytes] = []
    size = 0
    async for chunk in response.aiter_bytes():
        chunks.append(chunk)
        size += len(chunk)
        if size >= max_bytes:
            break
    data = b"".join(chunks)[:max_bytes]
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
    two_level = {"co", "com", "net", "org", "gov", "ac", "edu", "or", "ne", "go"}
    if parts[-2] in two_level and len(parts[-1]) == 2:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])
