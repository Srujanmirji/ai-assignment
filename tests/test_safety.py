import asyncio
import gzip
import time
import tracemalloc
from urllib.parse import urlsplit

import pytest

import safety
from safety import (
    SHARED_HOSTING_SUFFIXES,
    UnsafeUrl,
    ip_is_public,
    is_ip_literal,
    registrable_domain,
    resolve_public_ips,
    safe_fetch,
    validate_url,
)


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1",
        "http://localhost:80",
        "http://169.254.169.254/latest/meta-data",
        "https://10.0.0.5/admin",
        "http://[::1]/",
        "https://metadata.google.internal",
        "ftp://example.com",
        "https://user:secret@example.com",
        "https://example.com:8080",
        "https://intranet.local",
        "",
    ],
)
def test_validate_url_rejects_unsafe_targets(url: str) -> None:
    with pytest.raises(UnsafeUrl):
        validate_url(url)


def test_validate_url_adds_scheme_and_keeps_public_host() -> None:
    assert validate_url("example.com") == "https://example.com"
    assert validate_url("http://example.com/a?b=1") == "http://example.com/a?b=1"


def test_ip_helpers() -> None:
    assert is_ip_literal("93.184.216.34")
    assert not is_ip_literal("example.com")
    assert ip_is_public("93.184.216.34")
    assert not ip_is_public("10.1.2.3")
    assert not ip_is_public("100.100.100.200")
    assert not ip_is_public("not-an-ip")


@pytest.mark.parametrize(
    "host,expected",
    [
        ("www.example.com", "example.com"),
        ("example.com", "example.com"),
        ("shop.example.co.uk", "example.co.uk"),
        ("a.b.c.d.example.com", "example.com"),
        ("93.184.216.34", "93.184.216.34"),
        ("a.b.com.au", "b.com.au"),
        ("www.shop.co.in", "shop.co.in"),
        ("loja.exemplo.com.br", "exemplo.com.br"),
        ("evil.vercel.app", "evil.vercel.app"),
        ("www.evil.vercel.app", "evil.vercel.app"),
        ("x.github.io", "x.github.io"),
        ("a.b.pages.dev", "b.pages.dev"),
        ("bucket.s3.amazonaws.com", "bucket.s3.amazonaws.com"),
        ("www.amazonaws.com", "amazonaws.com"),
        ("vercel.app", "vercel.app"),
    ],
)
def test_registrable_domain(host: str, expected: str) -> None:
    assert registrable_domain(host) == expected


def test_safe_fetch_refuses_private_target() -> None:
    result = asyncio.run(safe_fetch("http://127.0.0.1:80/"))
    assert result.error_kind == "blocked"
    assert result.status == 0


def test_resolve_public_ips_rejects_private_literal() -> None:
    with pytest.raises(UnsafeUrl):
        asyncio.run(resolve_public_ips("192.168.1.10"))


def test_shared_hosting_suffixes_is_exported_frozenset() -> None:
    assert isinstance(SHARED_HOSTING_SUFFIXES, frozenset)
    assert {"vercel.app", "github.io", "s3.amazonaws.com", "r2.dev"} <= SHARED_HOSTING_SUFFIXES


BIG = 20_000_000


def _fetch_via_loopback(monkeypatch, urls: list[str], **kwargs):
    """Run safe_fetch against a loopback server that no hostname resolves to.

    Returns (results, per-request server log, elapsed seconds).
    """
    log: list[dict] = []

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        head = (await reader.readuntil(b"\r\n\r\n")).decode()
        path = head.split(" ")[1]
        host = next(line.split(":", 1)[1].strip() for line in head.split("\r\n") if line.lower().startswith("host:"))
        entry = {"path": path, "host": host, "sent": 0}
        log.append(entry)
        status = "302 Found\r\nLocation: /slow" if path == "/redirect" else "200 OK"
        size = 2 if path == "/slow" else BIG
        if path == "/slow":
            await asyncio.sleep(0.3)
        writer.write(f"HTTP/1.1 {status}\r\nContent-Type: text/html\r\nContent-Length: {size}\r\n\r\n".encode())
        try:
            for _ in range(size // 2 if size == 2 else size // 65536):
                writer.write(b"ok" if size == 2 else b"x" * 65536)
                await writer.drain()
                entry["sent"] += 2 if size == 2 else 65536
        except ConnectionError:
            pass
        finally:
            writer.close()

    async def fake_resolve(host: str) -> list[str]:
        return ["127.0.0.1"]

    async def run():
        server = await asyncio.start_server(handle, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        monkeypatch.setattr(safety, "ALLOWED_PORTS", {None, 80, 443, port})
        monkeypatch.setattr(safety, "resolve_public_ips", fake_resolve)
        started = time.monotonic()
        async with server:
            results = await asyncio.gather(*(safe_fetch(u.format(port=port), **kwargs) for u in urls))
            elapsed = time.monotonic() - started
            await asyncio.sleep(0.05)  # let the server notice closed connections
        return results, elapsed

    results, elapsed = asyncio.run(run())
    return results, log, elapsed


def test_safe_fetch_connects_to_validated_ip_and_keeps_host_header(monkeypatch) -> None:
    # pinned.invalid never resolves, so a reply proves the socket went to the validated IP.
    (result,), log, _ = _fetch_via_loopback(monkeypatch, ["http://pinned.invalid:{port}/slow"])
    assert result.error is None
    assert result.body == "ok"
    assert log[0]["host"].split(":")[0] == "pinned.invalid"


def test_safe_fetch_stops_downloading_at_max_bytes(monkeypatch) -> None:
    (result,), log, _ = _fetch_via_loopback(monkeypatch, ["http://pinned.invalid:{port}/big"], max_bytes=10_000)
    assert len(result.body) == 10_000
    assert log[0]["sent"] < BIG // 2


def test_safe_fetch_does_not_read_redirect_bodies(monkeypatch) -> None:
    (result,), log, _ = _fetch_via_loopback(monkeypatch, ["http://pinned.invalid:{port}/redirect"])
    assert result.body == "ok"
    assert result.final_url.endswith("/slow")
    assert [entry["path"] for entry in log] == ["/redirect", "/slow"]
    assert log[0]["sent"] < BIG // 2


def test_safe_fetches_overlap_instead_of_queueing(monkeypatch) -> None:
    results, _, elapsed = _fetch_via_loopback(
        monkeypatch, ["http://a.invalid:{port}/slow", "http://b.invalid:{port}/slow", "http://c.invalid:{port}/slow"]
    )
    assert [r.body for r in results] == ["ok", "ok", "ok"]
    assert elapsed < 0.6  # three 0.3s responses back to back would take 0.9s


def test_no_global_dns_pinning_state_remains() -> None:
    assert not hasattr(safety, "pinned_dns")
    assert not hasattr(safety, "_PIN_LOCK")


# ---- review regressions -----------------------------------------------------

def _serve(monkeypatch, respond, paths: list[str], **kwargs):
    """Fetch http://<path> from a loopback server driven by ``respond(head, writer)``.

    Only *.invalid resolves (to loopback); every other name goes to the real
    resolver, which the tests only reach with names that fail before any lookup.
    Returns (results, request heads, resolved hostnames, elapsed seconds).
    """
    heads: list[str] = []
    resolved: list[str] = []
    real_resolve = safety.resolve_public_ips

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        head = (await reader.readuntil(b"\r\n\r\n")).decode()
        heads.append(head)
        try:
            await respond(head, writer)
            await writer.drain()
        except ConnectionError:
            pass
        finally:
            writer.close()

    async def fake_resolve(host: str) -> list[str]:
        resolved.append(host)
        return ["127.0.0.1"] if host.rstrip(".").endswith(".invalid") or host.endswith(".de") else await real_resolve(host)

    async def run():
        server = await asyncio.start_server(handle, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        monkeypatch.setattr(safety, "ALLOWED_PORTS", {None, 80, 443, port})
        monkeypatch.setattr(safety, "resolve_public_ips", fake_resolve)
        started = time.monotonic()
        async with server:
            results = await asyncio.gather(*(safe_fetch(f"http://{p}".format(port=port), **kwargs) for p in paths))
        return results, time.monotonic() - started

    results, elapsed = asyncio.run(run())
    return results, heads, resolved, elapsed


def _header(head: str, name: str) -> str:
    return next(line.split(":", 1)[1].strip() for line in head.split("\r\n") if line.lower().startswith(name + ":"))


def _reply(body: bytes, extra: str = "", status: str = "200 OK") -> bytes:
    return (f"HTTP/1.1 {status}\r\nContent-Type: text/html\r\nContent-Length: {len(body)}\r\n{extra}\r\n").encode() + body


def test_gzip_bomb_is_never_inflated_past_the_cap(monkeypatch) -> None:
    bomb = gzip.compress(b"a" * 20_000_000)  # about 20 KB on the wire

    async def respond(head: str, writer: asyncio.StreamWriter) -> None:
        writer.write(_reply(bomb, "Content-Encoding: gzip\r\n"))

    tracemalloc.start()
    try:
        (result,), heads, _, _ = _serve(monkeypatch, respond, ["pinned.invalid:{port}/"], max_bytes=1000)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert result.body == "a" * 1000
    assert peak < 5_000_000, f"{peak:,} bytes allocated for a 1,000 byte cap"
    # brotli and zstd expand far more per chunk than gzip, so they are never requested.
    assert _header(heads[0], "accept-encoding") == "gzip"


def test_gzip_body_is_decoded(monkeypatch) -> None:
    async def respond(head: str, writer: asyncio.StreamWriter) -> None:
        writer.write(_reply(gzip.compress(b"<p>hello</p>"), "Content-Encoding: gzip\r\n"))

    (result,), *_ = _serve(monkeypatch, respond, ["pinned.invalid:{port}/"])
    assert (result.error, result.body) == (None, "<p>hello</p>")


def test_unrequested_content_encoding_is_an_error_not_a_body(monkeypatch) -> None:
    async def respond(head: str, writer: asyncio.StreamWriter) -> None:
        writer.write(_reply(b"\x1b\x03\x00\xf8", "Content-Encoding: br\r\n"))

    (result,), *_ = _serve(monkeypatch, respond, ["pinned.invalid:{port}/"])
    assert result.error_kind == "network"
    assert result.body == ""


@pytest.mark.parametrize("url", ["https://exa\tmple.com/", "https://[::1", "https://xn--a.com/"])
def test_validate_url_rejects_unparseable_urls(url: str) -> None:
    with pytest.raises(UnsafeUrl):
        validate_url(url)


@pytest.mark.parametrize("host", ["a..b.com", "a" * 70 + ".com"])
def test_resolve_rejects_names_dns_cannot_encode(host: str) -> None:
    with pytest.raises(UnsafeUrl):
        asyncio.run(resolve_public_ips(host))


@pytest.mark.parametrize(("location", "kind"), [
    ("http://a..b.com/", "blocked"),
    ("http://" + "a" * 70 + ".com/", "blocked"),
    ("http://xn--a.com/", "blocked"),
    ("http://[::1", "network"),  # httpx itself reports this one, as a protocol error
])
def test_malformed_redirect_target_is_a_result_not_an_exception(monkeypatch, location: str, kind: str) -> None:
    async def respond(head: str, writer: asyncio.StreamWriter) -> None:
        writer.write(_reply(b"", f"Location: {location}\r\n", "302 Found"))

    (result,), *_ = _serve(monkeypatch, respond, ["pinned.invalid:{port}/"])
    assert result.error_kind == kind
    assert result.body == ""


def test_idn_host_is_resolved_under_the_name_sent_on_the_wire(monkeypatch) -> None:
    async def respond(head: str, writer: asyncio.StreamWriter) -> None:
        location = "Location: http://straße.de:{port}/b\r\n".format(port=_header(head, "host").split(":")[1])
        writer.write(_reply(b"", location, "302 Found") if " /a " in head else _reply(b"ok"))

    (result,), heads, resolved, _ = _serve(monkeypatch, respond, ["faß.de:{port}/a"])
    assert result.body == "ok"
    # IDNA 2003 would look up fass.de / strasse.de: a different site than the Host header names.
    assert resolved == ["xn--fa-hia.de", "xn--strae-oqa.de"]
    assert [_header(h, "host").split(":")[0] for h in heads] == resolved


def test_slow_drip_response_hits_the_hop_deadline(monkeypatch) -> None:
    async def respond(head: str, writer: asyncio.StreamWriter) -> None:
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: 30\r\n\r\n")
        for _ in range(30):  # every byte arrives well inside the read timeout
            writer.write(b"x")
            await writer.drain()
            await asyncio.sleep(0.05)

    monkeypatch.setattr(safety, "HOP_DEADLINE", 0.3, raising=False)
    (result,), _, _, elapsed = _serve(monkeypatch, respond, ["pinned.invalid:{port}/"])
    assert result.error_kind == "timeout"
    assert elapsed < 1.2


def test_hops_are_attached_to_the_result(monkeypatch) -> None:
    async def respond(head: str, writer: asyncio.StreamWriter) -> None:
        port = _header(head, "host").split(":")[1]
        redirect = _reply(b"", f"Location: http://b.invalid:{port}/landing\r\n", "302 Found")
        writer.write(redirect if "a.invalid" in head else _reply(b"ok"))

    (result,), *_ = _serve(monkeypatch, respond, ["a.invalid:{port}/"])
    assert result.body == "ok"
    assert [(urlsplit(h.url).hostname, h.status) for h in result.hops] == [("a.invalid", 302), ("b.invalid", 200)]
    assert result.hops[0].location == result.final_url
    assert result.hops[1].location is None


def test_trailing_dot_is_dropped_from_the_host() -> None:
    assert validate_url("https://example.com./a?b=1") == "https://example.com/a?b=1"
    with pytest.raises(UnsafeUrl):
        validate_url("http://localhost./")


def test_trailing_dot_host_is_fetched_under_its_plain_name(monkeypatch) -> None:
    async def respond(head: str, writer: asyncio.StreamWriter) -> None:
        port = _header(head, "host").split(":")[1]
        writer.write(_reply(b"ok") if " /b " in head else _reply(b"", f"Location: http://b.invalid.:{port}/b\r\n", "302 Found"))

    (result,), heads, *_ = _serve(monkeypatch, respond, ["a.invalid.:{port}/a"])
    assert result.body == "ok"
    assert [_header(h, "host").split(":")[0] for h in heads] == ["a.invalid", "b.invalid"]


@pytest.mark.parametrize("address", ["64:ff9b::1", "64:ff9b:1::1", "2002::1", "2001::1", "2606:4700::1111%en0"])
def test_only_native_unscoped_ipv6_is_eligible_for_egress(address: str) -> None:
    assert not ip_is_public(address)
    assert ip_is_public("2606:4700::1111")


@pytest.mark.parametrize("value", ["https://@example.com/", "https://example.com/a\nb"])
def test_validator_refuses_userinfo_and_embedded_control_characters(value: str) -> None:
    with pytest.raises(UnsafeUrl):
        validate_url(value)


def test_https_records_verified_peer_before_response_stream_closes(monkeypatch) -> None:
    import httpx

    class Peer:
        def getpeercert(self):
            return {"notAfter": "Jan  1 00:00:00 2099 GMT", "issuer": ((("organizationName", "Fixture CA"),),)}

        def version(self):
            return "TLSv1.3"

        def cipher(self):
            return ("TLS_AES_256_GCM_SHA384", "TLSv1.3", 256)

    class Stream:
        def get_extra_info(self, name):
            assert name == "ssl_object"
            return Peer()

    async def addresses(host):
        return ["93.184.216.34"]

    async def send(self, request):
        if request.url.path == "/change":
            return httpx.Response(302, headers={"Location": "http://example.com/"}, extensions={"network_stream": Stream()})
        return httpx.Response(200, stream=httpx.ByteStream(b"ok"), extensions={"network_stream": Stream()})

    monkeypatch.setattr(safety, "resolve_public_ips", addresses)
    monkeypatch.setattr(safety._PinnedTransport, "handle_async_request", send)
    result = asyncio.run(safe_fetch("https://example.com/"))
    assert result.tls["version"] == "TLSv1.3"
    assert result.tls["issuer"] == "Fixture CA"
    assert result.tls["days_left"] > 0
    assert result.tls["ip"] == result.resolved_ip
    downgraded = asyncio.run(safe_fetch("https://example.com/change"))
    assert downgraded.final_url == "http://example.com/"
    assert downgraded.tls == {}
