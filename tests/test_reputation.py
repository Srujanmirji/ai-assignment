"""Provider handling with local DNS and RDAP response records."""
import asyncio
import json

import dns.message
import dns.rcode
import dns.rdatatype
import dns.resolver
import dns.rrset
import pytest

import reputation
from safety import FetchResult


@pytest.mark.parametrize(("function", "answers", "state", "expected"), [
    (reputation.cloudflare_blocklist, [], "nxdomain", (False, None)),
    (reputation.cloudflare_blocklist, ["0.0.0.0"], "answers", (True, True)),
    (reputation.quad9, [], "nodata", (False, None)),
    (reputation.quad9, [], "nxdomain", (False, None)),
    (reputation.quad9, [], "quad9-blocked", (True, True)),
    (reputation.spamhaus_dbl, ["127.0.1.4"], "answers", (True, True)),
    (reputation.spamhaus_dbl, ["127.0.1.255"], "answers", (False, None)),
    (reputation.spamhaus_dbl, ["127.255.255.254"], "answers", (False, None)),
    (reputation.spamhaus_dbl, [], "nxdomain", (True, False)),
    (reputation.surbl, ["127.0.0.1"], "answers", (False, None)),
    (reputation.surbl, ["127.0.0.16"], "answers", (True, True)),
    (reputation.surbl, ["93.184.216.34"], "answers", (False, None)),
])
def test_provider_verdicts(monkeypatch, function, answers, state, expected) -> None:
    async def fake_dns(*args):
        return answers, state

    monkeypatch.setattr(reputation, "_dns_answers", fake_dns)
    result = asyncio.run(function("example.com"))
    assert (result.available, result.data.get("listed")) == expected


@pytest.mark.parametrize(("authority", "expected"), [(False, "quad9-blocked"), (True, "nxdomain")])
def test_quad9_classifies_documented_nxdomain_authority(monkeypatch, authority, expected) -> None:
    query = dns.message.make_query("example.com", dns.rdatatype.A)
    response = dns.message.make_response(query)
    response.set_rcode(dns.rcode.NXDOMAIN)
    if authority:
        response.authority.append(dns.rrset.from_text("example.com.", 60, "IN", "SOA",
                                                     "ns.example.com. admin.example.com. 1 60 60 60 60"))

    class FixtureResolver:
        async def resolve(self, *_):
            qname = query.question[0].name
            raise dns.resolver.NXDOMAIN(qnames=[qname], responses={qname: response})

    monkeypatch.setattr(reputation, "_resolver", lambda _: FixtureResolver())
    assert asyncio.run(reputation._dns_answers("example.com", reputation.QUAD9)) == ([], expected)


@pytest.mark.parametrize("record", [
    [], {"events": {}}, {"events": [None]},
    {"events": [{"eventAction": "registration", "eventDate": "2007-10-09T00:00:00"}]},
    {"events": [{"eventAction": "registration", "eventDate": "9999-10-09T00:00:00Z"}]},
])
def test_invalid_rdap_is_unavailable_and_not_cached(monkeypatch, record) -> None:
    async def fake_fetch(url, **kwargs):
        return FetchResult(url, url, 200, body=json.dumps(record))

    monkeypatch.setattr(reputation, "safe_fetch", fake_fetch)
    assert not asyncio.run(reputation.domain_age("example.invalid")).available
    assert reputation._cache_get("age:example.invalid") is None


def test_rdap_success_survives_unusable_registrar_data(monkeypatch) -> None:
    async def fake_fetch(url, **kwargs):
        return FetchResult(url, url, 200, body=json.dumps({
            "events": [None, {"eventAction": "registration", "eventDate": "2007-10-09T00:00:00Z"}],
            "entities": [{"roles": ["registrar"], "vcardArray": ["vcard", [["fn"]]]}],
        }))

    monkeypatch.setattr(reputation, "safe_fetch", fake_fetch)
    result = asyncio.run(reputation.domain_age("registrar.invalid"))
    assert result.available
    assert result.data["age_days"] > 730


def test_reputation_cache_limits_entries_and_expires(monkeypatch) -> None:
    from collections import OrderedDict

    monkeypatch.setattr(reputation, "_cache", OrderedDict())
    monkeypatch.setattr(reputation, "CACHE_SIZE", 2)
    clock = [100.0]
    monkeypatch.setattr(reputation.time, "monotonic", lambda: clock[0])
    value = reputation.ReputationResult(True, "valid", "recent fetch")
    for key in ("one", "two", "three"):
        reputation._cache_put(key, value)
    assert reputation._cache_get("one") is None
    assert reputation._cache_get("three") is value
    clock[0] += reputation.CACHE_TTL
    assert reputation._cache_get("three") is None


def test_ip_literal_does_not_query_domain_reputation(monkeypatch) -> None:
    async def unexpected_dns(*args):
        pytest.fail("IP input should not start a provider query")

    monkeypatch.setattr(reputation, "_dns_answers", unexpected_dns)
    assert all(not row.available for row in asyncio.run(reputation.gather_reputation("8.8.8.8")).values())
