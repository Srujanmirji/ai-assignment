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
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import UTC, datetime

import dns.asyncresolver
import dns.exception
import dns.resolver

from safety import FetchResult, is_ip_literal, registrable_domain, safe_fetch

CLOUDFLARE_FAMILIES = "1.1.1.2"
QUAD9 = "9.9.9.9"
PUBLIC_RESOLVER = "8.8.8.8"
CACHE_TTL = 3600
CACHE_SIZE = 512

_cache: OrderedDict[str, tuple[float, ReputationResult]] = OrderedDict()


def _cache_get(key: str) -> ReputationResult | None:
    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < CACHE_TTL:
        _cache.move_to_end(key)
        return hit[1]
    _cache.pop(key, None)
    return None


def _cache_put(key: str, value: ReputationResult) -> None:
    _cache[key] = (time.monotonic(), value)
    _cache.move_to_end(key)
    if len(_cache) > CACHE_SIZE:
        _cache.popitem(last=False)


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
        return cached

    rdap_url = f"https://rdap.org/domain/{domain}"
    try:
        fetched: FetchResult = await safe_fetch(rdap_url, max_bytes=400_000, accept="application/rdap+json,application/json")
    except Exception as exc:  # noqa: BLE001
        return ReputationResult(False, "Domain age unavailable", f"RDAP lookup failed: {exc.__class__.__name__}")

    if fetched.error or not 200 <= fetched.status < 300:
        return ReputationResult(
            False,
            "Domain age unavailable",
            f"RDAP returned no record for {domain} (HTTP {fetched.status or 'n/a'})"
            + (f": {fetched.error}" if fetched.error else ""),
            {"source": rdap_url},
        )

    try:
        payload = json.loads(fetched.body)
    except json.JSONDecodeError:
        return ReputationResult(False, "Domain age unavailable", "RDAP response was not valid JSON")

    if not isinstance(payload, dict):
        return ReputationResult(False, "Domain age unavailable", "RDAP response was not a domain object")
    events = payload.get("events")
    registered = next(
        (event.get("eventDate") for event in events
         if isinstance(event, dict) and event.get("eventAction") == "registration"),
        None,
    ) if isinstance(events, list) else None
    if not isinstance(registered, str) or not registered:
        return ReputationResult(False, "Domain age unavailable", f"No registration event in the RDAP record for {domain}")

    try:
        created = datetime.fromisoformat(registered)
    except ValueError:
        return ReputationResult(False, "Domain age unavailable", f"Unreadable registration date {registered!r}")

    now = datetime.now(UTC)
    if created.tzinfo is None or created > now:
        return ReputationResult(False, "Domain age unavailable", "RDAP registration date lacks a usable timestamp")
    age_days = (now - created).days
    registrar = ""
    entities = payload.get("entities")
    for entity in entities if isinstance(entities, list) else []:
        if not isinstance(entity, dict) or not isinstance(entity.get("roles"), list) or "registrar" not in entity["roles"]:
            continue
        vcard = entity.get("vcardArray")
        if not isinstance(vcard, list) or len(vcard) < 2 or not isinstance(vcard[1], list):
            continue
        for item in vcard[1]:
            if isinstance(item, list) and len(item) > 3 and item[0] == "fn" and isinstance(item[3], str):
                registrar = item[3][:160]
                break
        if registrar:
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
    """Return addresses and distinguish nonexistent names, empty A records and resolver failures."""
    try:
        response = await _resolver(nameserver).resolve(name, "A")
        return sorted({r.to_text() for r in response}), "answers"
    except dns.resolver.NXDOMAIN as exc:
        responses = exc.responses()
        if nameserver == QUAD9 and len(responses) == 1 and not next(iter(responses.values())).authority:
            return [], "quad9-blocked"
        return [], "nxdomain"
    except dns.resolver.NoAnswer:
        return [], "nodata"
    except (dns.resolver.NoNameservers, dns.exception.Timeout, dns.resolver.LifetimeTimeout, OSError):
        return [], "unavailable"


def _listing_from(answers: list[str], state: str, valid_codes: set[str]) -> str:
    if state == "nxdomain":
        return "clean"
    if state == "answers" and valid_codes.intersection(answers):
        return "listed"
    return "unavailable"


SPAMHAUS_CODES = {f"127.0.1.{part}" for part in (*range(2, 100), *range(102, 200))}
SURBL_CODES = {f"127.0.0.{part}" for part in range(2, 255)}


async def cloudflare_blocklist(domain: str) -> ReputationResult:
    """Cloudflare 1.1.1.2 answers 0.0.0.0 for malware/phishing domains."""
    domain = registrable_domain(domain)
    answers, state = await _dns_answers(domain, CLOUDFLARE_FAMILIES)
    if state != "answers" or not answers:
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
    verdict = _listing_from(answers, state, SPAMHAUS_CODES)
    if verdict == "unavailable":
        return ReputationResult(False, "Spamhaus DBL unavailable", "Spamhaus returned no interpretable listing result")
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
    verdict = _listing_from(answers, state, SURBL_CODES)
    if verdict == "unavailable":
        return ReputationResult(False, "SURBL unavailable", "SURBL returned no interpretable listing result")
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
    if state != "quad9-blocked":
        return ReputationResult(
            False,
            "Quad9 check inconclusive",
            f"{QUAD9} returned no A record or documented block response for {domain}",
            {"source": f"DNS {QUAD9}"},
        )
    return ReputationResult(
        True,
        "Blocked by Quad9",
        f"{QUAD9} returned NXDOMAIN without an authority record for {domain}, Quad9's documented block response",
        {"listed": True, "answers": [], "source": f"DNS {QUAD9}"},
    )


async def gather_reputation(domain: str) -> dict[str, ReputationResult]:
    """Run every source concurrently; a failing source never blocks the others."""
    names = ("age", "cloudflare", "quad9", "spamhaus", "surbl")
    if is_ip_literal(domain):
        return {name: ReputationResult(False, f"{name} unavailable", "This source checks domain names")
                for name in names}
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
