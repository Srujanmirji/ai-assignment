import asyncio
import socket

import pytest

from trust_analyzer.safety import (
    UnsafeUrl,
    ip_is_public,
    is_ip_literal,
    pinned_dns,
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


def test_pinned_dns_overrides_then_restores() -> None:
    original = socket.getaddrinfo

    async def probe() -> list[str]:
        async with pinned_dns("rebind.test", ["93.184.216.34"]):
            answers = socket.getaddrinfo("rebind.test", 443, type=socket.SOCK_STREAM)
            return [entry[4][0] for entry in answers]

    assert asyncio.run(probe()) == ["93.184.216.34"]
    assert socket.getaddrinfo is original
