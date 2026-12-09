"""Free reputation sources. None of these need an API key.

* RDAP (rdap.org) for domain registration age and registrar.
* Cloudflare 1.1.1.2 (malware/phishing blocking resolver) for blocklisting.
* Spamhaus DBL and SURBL over DNS for abuse listings.

All failures degrade to ``available=False`` instead of raising, so a network
problem never turns into a false "malicious" verdict.
"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

import dns.asyncresolver
import dns.exception
import dns.resolver

from .safety import FetchResult, registrable_domain, safe_fetch

CLOUDFLARE_FAMILIES = "1.1.1.2"
QUAD9 = "9.9.9.9"
PUBLIC_RESOLVER = "8.8.8.8"
CACHE_TTL = 3600

_cache: dict[str, tuple[float, object]] = {}


def _cache_get(key: str):
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_TTL:
        return hit[1]
    return None


def _cache_put(key: str, value: object) -> None:
    _cache[key] = (time.time(), value)


@dataclass
class ReputationResult:
    available: bool
    summary: str
    evidence: str
    data: dict = field(default_factory=dict)


def _resolver(nameserver: str) -> dns.asyncresolver.Resolver:
    resolver = dns.asyncresolver.Resolver(configure=False)
    resolver.nameservers = [nameserver]
    resolver.timeout = 4
    resolver.lifetime = 6
    return resolver


async def domain_age(domain: str) -> ReputationResult:
    """Registration age from RDAP, the modern replacement for WHOIS."""
    domain = registrable_domain(domain)
    cached = _cache_get(f"age:{domain}")
    if cached:
        return cached  # type: ignore[return-value]

    rdap_url = f"https://rdap.org/domain/{domain}"
    try:
        fetched: FetchResult = await safe_fetch(rdap_url, max_bytes=400_000, accept="application/rdap+json,application/json")
    except Exception as exc:  # noqa: BLE001
        return ReputationResult(False, "Domain age unavailable", f"RDAP lookup failed: {exc.__class__.__name__}")

    if fetched.error or fetched.status >= 400:
        result = ReputationResult(
            False,
            "Domain age unavailable",
            f"RDAP returned no record for {domain} (HTTP {fetched.status or 'n/a'})"
            + (f": {fetched.error}" if fetched.error else ""),
            {"source": rdap_url},
        )
        _cache_put(f"age:{domain}", result)
        return result

    try:
        payload = json.loads(fetched.body)
    except json.JSONDecodeError:
        return ReputationResult(False, "Domain age unavailable", "RDAP response was not valid JSON")

    registered = None
    for event in payload.get("events", []):
        if event.get("eventAction") == "registration":
            registered = event.get("eventDate")
            break
    if not registered:
        return ReputationResult(False, "Domain age unavailable", f"No registration event in the RDAP record for {domain}")

    try:
        created = datetime.fromisoformat(registered.replace("Z", "+00:00"))
    except ValueError:
        return ReputationResult(False, "Domain age unavailable", f"Unreadable registration date {registered!r}")

    age_days = max(0, (datetime.now(timezone.utc) - created).days)
    registrar = ""
    for entity in payload.get("entities", []):
        if "registrar" in entity.get("roles", []):
            vcard = entity.get("vcardArray") or [None, []]
            for item in vcard[1] if len(vcard) > 1 else []:
                if item and item[0] == "fn":
                    registrar = item[3]
                    break
    evidence = (
        f"Registered {created.date().isoformat()} ({age_days:,} days ago)"
        + (f" via {registrar}" if registrar else "")
        + f" — RDAP record at {rdap_url}"
    )
    result = ReputationResult(
        True,
        f"Domain is {age_days:,} days old",
        evidence,
        {"age_days": age_days, "registered": created.date().isoformat(), "registrar": registrar, "source": rdap_url},
    )
    _cache_put(f"age:{domain}", result)
    return result


async def _dns_answers(name: str, nameserver: str) -> tuple[list[str], str]:
    """Return (answers, state) where state is 'listed', 'clean' or 'unavailable'."""
    try:
        response = await _resolver(nameserver).resolve(name, "A")
        return sorted({r.to_text() for r in response}), "answers"
    except dns.resolver.NXDOMAIN:
        return [], "clean"
    except dns.resolver.NoAnswer:
        return [], "clean"
    except (dns.resolver.NoNameservers, dns.exception.Timeout, dns.resolver.LifetimeTimeout, OSError):
        return [], "unavailable"


def _listing_from(answers: list[str], unavailable_prefixes: tuple[str, ...] = ()) -> str:
    for ip in answers:
        if any(ip.startswith(prefix) for prefix in unavailable_prefixes):
            return "unavailable"
        if ip.startswith("127.0.0.") and ip != "127.0.0.0":
            return "listed"
    return "clean"


async def cloudflare_blocklist(domain: str) -> ReputationResult:
    """Cloudflare 1.1.1.2 answers 0.0.0.0 for malware/phishing domains."""
    domain = registrable_domain(domain)
    answers, state = await _dns_answers(domain, CLOUDFLARE_FAMILIES)
    if state == "unavailable":
        return ReputationResult(False, "Cloudflare blocklist unavailable", f"Resolver {CLOUDFLARE_FAMILIES} did not answer for {domain}")
    null_routed = any(ip in {"0.0.0.0", "::"} for ip in answers)
    if null_routed:
        return ReputationResult(
            True,
            "Listed by Cloudflare for malware or phishing",
            f"{CLOUDFLARE_FAMILIES} returns 0.0.0.0 for {domain} (Cloudflare Families malware/phishing blocklist)",
            {"listed": True, "answers": answers, "source": f"DNS {CLOUDFLARE_FAMILIES}"},
        )
    return ReputationResult(
        True,
        "Not on the Cloudflare malware/phishing blocklist",
        f"{CLOUDFLARE_FAMILIES} resolves {domain} normally to {answers[0] if answers else 'no address'}",
        {"listed": False, "answers": answers, "source": f"DNS {CLOUDFLARE_FAMILIES}"},
    )


async def spamhaus_dbl(domain: str) -> ReputationResult:
    domain = registrable_domain(domain)
    answers, state = await _dns_answers(f"{domain}.dbl.spamhaus.org", PUBLIC_RESOLVER)
    if state == "unavailable":
        return ReputationResult(False, "Spamhaus DBL unavailable", f"DNS query for {domain}.dbl.spamhaus.org timed out")
    verdict = _listing_from(answers, unavailable_prefixes=("127.255.255.",))
    if verdict == "unavailable":
        return ReputationResult(False, "Spamhaus DBL unavailable", "Spamhaus refused the query from this resolver (public resolver block)")
    if verdict == "listed":
        return ReputationResult(
            True,
            "Listed by Spamhaus DBL",
            f"{domain} is listed on Spamhaus Domain Block List ({', '.join(answers)})",
            {"listed": True, "answers": answers, "source": "dbl.spamhaus.org"},
        )
    return ReputationResult(
        True,
        "Not on the Spamhaus Domain Block List",
        f"No DBL entry for {domain}",
        {"listed": False, "answers": answers, "source": "dbl.spamhaus.org"},
    )


async def surbl(domain: str) -> ReputationResult:
    domain = registrable_domain(domain)
    answers, state = await _dns_answers(f"{domain}.multi.surbl.org", PUBLIC_RESOLVER)
    if state == "unavailable":
        return ReputationResult(False, "SURBL unavailable", f"DNS query for {domain}.multi.surbl.org timed out")
    verdict = _listing_from(answers)
    if verdict == "listed":
        return ReputationResult(
            True,
            "Listed by SURBL",
            f"{domain} is listed on SURBL ({', '.join(answers)})",
            {"listed": True, "answers": answers, "source": "multi.surbl.org"},
        )
    return ReputationResult(
        True,
        "Not on SURBL",
        f"No SURBL entry for {domain}",
        {"listed": False, "answers": answers, "source": "multi.surbl.org"},
    )


async def quad9(domain: str) -> ReputationResult:
    """Quad9 answers NXDOMAIN for domains on its malware/phishing feed."""
    domain = registrable_domain(domain)
    answers, state = await _dns_answers(domain, QUAD9)
    if state == "unavailable":
        return ReputationResult(False, "Quad9 unavailable", f"Resolver {QUAD9} did not answer for {domain}")
    if answers:
        return ReputationResult(
            True,
            "Not on the Quad9 blocklist",
            f"{QUAD9} resolves {domain} to {answers[0]} (not blocked)",
            {"listed": False, "answers": answers, "source": f"DNS {QUAD9}"},
        )
    control, control_state = await _dns_answers(domain, PUBLIC_RESOLVER)
    if control_state == "unavailable" or not control:
        return ReputationResult(
            False,
            "Quad9 check inconclusive",
            f"{QUAD9} returned no address for {domain}, but the domain does not resolve through {PUBLIC_RESOLVER} either, so blocking cannot be proven",
            {"source": f"DNS {QUAD9}"},
        )
    return ReputationResult(
        True,
        "Blocked by Quad9",
        f"{QUAD9} returns NXDOMAIN for {domain} while {PUBLIC_RESOLVER} resolves it to {control[0]} — Quad9's malware/phishing feed lists it",
        {"listed": True, "answers": [], "source": f"DNS {QUAD9}"},
    )


async def gather_reputation(domain: str) -> dict[str, ReputationResult]:
    """Run every source concurrently; a failing source never blocks the others."""
    names = ("age", "cloudflare", "quad9", "spamhaus", "surbl")
    results = await asyncio.gather(
        domain_age(domain),
        cloudflare_blocklist(domain),
        quad9(domain),
        spamhaus_dbl(domain),
        surbl(domain),
        return_exceptions=True,
    )
    out: dict[str, ReputationResult] = {}
    for name, result in zip(names, results):
        if isinstance(result, BaseException):
            out[name] = ReputationResult(False, f"{name} unavailable", f"{name} check raised {result.__class__.__name__}")
        else:
            out[name] = result
    return out
