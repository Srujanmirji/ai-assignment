import asyncio
import ssl

import pytest
from bs4 import BeautifulSoup

import scanner
from safety import FetchResult, Hop, registrable_domain
from scanner import (
    Finding,
    Report,
    _contact_details,
    _has_org_markup,
    _imitation_finding,
    _impersonation,
    _redirect_findings,
    _tls_finding,
    _url_hygiene,
    compute_score,
    grade_for,
    score_caps,
)


def _finding(status: str, points: float, cap: float) -> Finding:
    return Finding("x", "X", "transport", points, cap, status, "evidence")


def test_score_is_normalised_over_checks_that_ran() -> None:
    score, confidence = compute_score([_finding("pass", 60, 60), _finding("unavailable", 0, 8)])
    assert score == 100
    assert confidence == "medium"


def test_unavailable_checks_do_not_lower_the_score() -> None:
    with_outage = compute_score([_finding("pass", 55, 55), _finding("unavailable", 0, 45)])
    without = compute_score([_finding("pass", 55, 55)])
    assert with_outage[0] == without[0] == 100


def test_unavailable_checks_still_count_as_evidence_gap() -> None:
    score, confidence = compute_score([_finding("pass", 20, 20), _finding("unavailable", 0, 80)])
    assert score == 70, "a thin evidence base must not be reported as a confident 100"
    assert confidence == "low"


def test_thin_evidence_is_capped() -> None:
    score, confidence = compute_score([_finding("pass", 6, 6)])
    assert score == 70
    assert confidence == "low"


def test_unreachable_site_is_capped_at_30() -> None:
    score, _ = compute_score([_finding("pass", 100, 100)], home_error="timed out")
    assert score == 30


def test_grade_boundaries() -> None:
    assert [grade_for(s) for s in (95, 90, 85, 80, 70, 65, 55, 50, 20)] == [
        "A", "A", "B", "B", "C", "C", "D", "D", "F",
    ]


def test_url_hygiene_flags_ip_literal() -> None:
    points, signals = _url_hygiene("http://93.184.216.34/login", "93.184.216.34")
    assert points == 0
    assert any("raw IP" in s for s in signals)


def test_url_hygiene_flags_brand_inside_registrable_domain() -> None:
    points, signals = _url_hygiene("https://paypal-secure.com/login", "paypal-secure.com")
    assert points == 0
    assert any("paypal" in s for s in signals)


def test_url_hygiene_flags_brand_subdomain() -> None:
    points, signals = _url_hygiene("https://paypal.account-check.net/", "account-check.net")
    assert points == 0
    assert any("impersonates" in s for s in signals)


def test_url_hygiene_accepts_official_brand_domain() -> None:
    points, signals = _url_hygiene("https://www.paypal.com/signin", "paypal.com")
    assert points == 6
    assert signals == []


def test_url_hygiene_flags_punycode_and_port() -> None:
    points, signals = _url_hygiene("https://xn--pypal-4ve.com:8443/", "xn--pypal-4ve.com")
    assert points == 0
    assert any("punycode" in s for s in signals)
    assert any("port" in s for s in signals)


def test_impersonation_requires_password_field() -> None:
    soup = BeautifulSoup("<title>PayPal Login</title><input type='password'>", "html.parser")
    assert "phishing" in _impersonation(soup, "paypal-secure.com", "PayPal Login")
    soup_no_form = BeautifulSoup("<title>PayPal Login</title>", "html.parser")
    assert _impersonation(soup_no_form, "paypal-secure.com", "PayPal Login") == ""
    soup_real = BeautifulSoup("<title>PayPal</title><input type='password'>", "html.parser")
    assert _impersonation(soup_real, "paypal.com", "PayPal") == ""


def test_contact_details_extracts_channels() -> None:
    text = "Mail legal@example.com or call +1 415 555 0134. 1600 Amphitheatre Parkway, Mountain View."
    contact = _contact_details(text)
    assert contact["emails"] == ["legal@example.com"]
    assert contact["phones"]


def test_redirect_findings_report_depth_and_safety() -> None:
    home = FetchResult(url="http://example.com", final_url="https://example.com/", status=200)
    hops = [
        Hop(url="http://example.com", status=301, location="http://other.net/"),
        Hop(url="http://other.net/", status=302, location="https://third.net/"),
        Hop(url="https://third.net/", status=301, location="https://example.com/"),
    ]
    rows = {f.id: f for f in _redirect_findings(hops, home)}
    assert rows["redirect-depth"].status == "partial"
    assert rows["redirect-safety"].status == "fail"
    evidence = rows["redirect-safety"].evidence
    assert "cross-domain" in evidence


def test_direct_answer_reports_no_redirect() -> None:
    home = FetchResult(url="https://example.com", final_url="https://example.com/", status=200)
    hops = [Hop(url="https://example.com", status=200)]
    rows = {f.id: f for f in _redirect_findings(hops, home)}
    assert rows["redirect-depth"].status == "pass"
    assert rows["redirect-safety"].status == "pass"
    assert "answered directly" in rows["redirect-depth"].evidence


def test_report_serialisation_separates_statuses(report: Report) -> None:
    payload = report.as_dict()
    assert payload["score"] == report.score
    assert payload["verified_count"] == 7
    assert payload["evidence_count"] == 8
    assert [issue["id"] for issue in payload["issues"]] == ["header-csp"]
    headers = next(c for c in payload["categories"] if c["id"] == "headers")
    assert headers["earned"] == 4 and headers["available"] == 7


# ---- hard caps --------------------------------------------------------------

def _healthy() -> list[Finding]:
    return [_finding("pass", 90, 90)]


def test_blocklist_listing_caps_score_at_20() -> None:
    listed = Finding("blocklist-cf", "Cloudflare list", "reputation", 0, 4, "fail", "listed")
    score, _ = compute_score([*_healthy(), listed])
    assert score == 20
    caps = score_caps([*_healthy(), listed])
    assert [c["limit"] for c in caps] == [20]
    assert "Cloudflare list" in caps[0]["reason"]


def test_impersonation_finding_caps_score_at_35() -> None:
    imp = Finding("impersonation", "Brand impersonation", "redirects", 0, 0, "fail", "password field")
    assert compute_score([*_healthy(), imp])[0] == 35
    assert score_caps([*_healthy(), imp])[0]["limit"] == 35


def test_lookalike_url_caps_score_but_plain_hygiene_failure_does_not() -> None:
    lookalike = _imitation_finding("paypa1.com", has_password=False, young=False)
    assert lookalike is not None
    assert compute_score([*_healthy(), lookalike])[0] == 35
    raw_ip = Finding("url-hygiene", "URL hygiene", "redirects", 0, 6, "fail", "host is a raw IP address")
    assert compute_score([*_healthy(), raw_ip])[0] == 94
    assert score_caps([*_healthy(), raw_ip]) == []


def test_caps_that_do_not_bind_are_not_reported() -> None:
    assert score_caps(_healthy()) == []
    assert score_caps([_finding("pass", 6, 6)])[0]["limit"] == 70
    assert score_caps([_finding("pass", 100, 100)], home_error="timed out")[0]["limit"] == 30


def test_report_as_dict_exposes_caps(report: Report) -> None:
    assert report.as_dict()["caps"] == []
    report.meta["caps"] = [{"limit": 20, "reason": "listed"}]
    assert report.as_dict()["caps"] == [{"limit": 20, "reason": "listed"}]


# ---- brand rules ------------------------------------------------------------

@pytest.mark.parametrize("host", ["amazon.in", "www.amazon.in", "google.co.in", "apple.co.uk"])
def test_brand_named_registrable_domain_is_not_impersonation(host: str) -> None:
    points, signals = _url_hygiene(f"https://{host}/", registrable_domain(host))
    assert (points, signals) == (6, [])


def test_impersonation_ignores_brand_named_registrable_domain() -> None:
    soup = BeautifulSoup("<title>Amazon Sign-In</title><input type='password'>", "html.parser")
    assert _impersonation(soup, "www.amazon.in", "Amazon Sign-In") == ""


@pytest.mark.parametrize("host", ["paypal.evil.com", "paypal-login.example.net", "paypal.vercel.app"])
def test_brand_label_on_unrelated_domain_is_still_flagged(host: str) -> None:
    points, signals = _url_hygiene(f"https://{host}/", registrable_domain(host))
    assert points == 0
    assert any("impersonates" in s for s in signals)


@pytest.mark.parametrize("host", ["paypa1.com", "securepaypal.com", "g00gle.com", "arnazon.com", "paypa1-login.net"])
def test_lookalike_domains_fail_url_hygiene(host: str) -> None:
    points, signals = _url_hygiene(f"https://{host}/", host)
    assert points == 0
    assert any("lookalike" in s or "impersonates" in s for s in signals)


def test_one_edit_from_a_brand_is_a_minor_signal() -> None:
    points, signals = _url_hygiene("https://netfliix.com/", "netfliix.com")
    assert points == 3
    assert any("netflix" in s for s in signals)


@pytest.mark.parametrize("host", [
    "apple.com", "amazon.in", "google.com", "chase.com", "steampowered.com",
    "pineapple.com", "snapple.com", "usps.com", "dhl.de",
])
def test_real_sites_pass_url_hygiene_clean(host: str) -> None:
    assert _url_hygiene(f"https://{host}/", host) == (6, [])


def test_bait_word_in_registrable_label_is_a_minor_signal() -> None:
    points, signals = _url_hygiene("https://account-verify.net/", "account-verify.net")
    assert points == 3
    assert any("bait word" in s for s in signals)


# ---- organisation markup ----------------------------------------------------

def _ld(payload: str) -> BeautifulSoup:
    return BeautifulSoup(f'<script type="application/ld+json">{payload}</script>', "html.parser")


@pytest.mark.parametrize("payload", [
    '{"@type": "Organization", "name": "Acme", "address": {"@type": "PostalAddress", "streetAddress": "1 Road"}}',
    '{"@context": "https://schema.org", "@graph": [{"@type": "WebSite"}, {"@type": "Organization", "name": "Acme"}]}',
    '[{"@type": "WebSite"}, {"@type": "Corporation", "name": "Acme"}]',
    '{"@type": ["Organization", "Brand"], "name": "Acme"}',
    '{"@type": "WebSite", "publisher": {"@type": "Organization", "name": "Acme"}}',
])
def test_org_markup_found_in_nested_json_ld(payload: str) -> None:
    assert "Acme" in _has_org_markup(_ld(payload))


def test_org_markup_absent_or_broken() -> None:
    assert _has_org_markup(_ld('{"@type": "WebSite", "name": "Acme"}')) == ""
    assert _has_org_markup(_ld("{not json")) == ""
    assert _has_org_markup(_ld("[" * 50 + '{"@type": "Organization"}' + "]" * 50)) == ""


# ---- TLS --------------------------------------------------------------------

def _probe_with(monkeypatch, exc: Exception) -> dict:
    async def fake_ips(host: str) -> list[str]:
        return ["93.184.216.34"]

    async def fake_open(*args, **kwargs):
        raise exc

    monkeypatch.setattr(scanner, "resolve_public_ips", fake_ips)
    monkeypatch.setattr(scanner.asyncio, "open_connection", fake_open)
    return asyncio.run(scanner.tls_probe("example.com"))


def test_rejected_certificate_is_a_fail(monkeypatch) -> None:
    tls = _probe_with(monkeypatch, ssl.SSLCertVerificationError(1, "certificate has expired"))
    finding = _tls_finding(tls, "example.com")
    assert (finding.status, finding.points, finding.max_points) == ("fail", 0, 8)
    assert "certificate rejected" in finding.evidence


@pytest.mark.parametrize("exc", [ConnectionRefusedError(), TimeoutError()])
def test_no_tls_listener_stays_unavailable(monkeypatch, exc: Exception) -> None:
    finding = _tls_finding(_probe_with(monkeypatch, exc), "example.com")
    assert finding.status == "unavailable"


# ---- review regressions -----------------------------------------------------

def _hygiene_finding(host: str) -> Finding:
    points, signals = _url_hygiene(f"https://{host}/", registrable_domain(host))
    return Finding("url-hygiene", "URL hygiene", "redirects", points, 6, "fail" if points == 0 else "pass",
                   "; ".join(signals))


@pytest.mark.parametrize("host", ["xn--mnchen-3ya.de", "xn--caf-dma.fr"])
def test_punycode_host_is_not_capped_as_brand_imitation(host: str) -> None:
    # The punycode signal says "lookalike characters"; no brand is involved, so nothing caps.
    assert score_caps([*_healthy(), _hygiene_finding(host)]) == []
    assert _imitation_finding(host, has_password=True, young=True) is None


@pytest.mark.parametrize("host", [
    "google-analytics.com", "amazon-adsystem.com", "icloud-content.com", "instagram-engineering.com",
    "outlook.live.com", "outlook.office.com", "gmail.googleblog.com", "google.github.io",
    "microsoft.github.io", "facebook.github.io", "adobelogin.com",
])
def test_brand_owned_hosts_are_clean(host: str) -> None:
    assert _url_hygiene(f"https://{host}/", registrable_domain(host)) == (6, [])
    assert _imitation_finding(host, has_password=True, young=False) is None


def test_bare_brand_label_loses_points_but_does_not_cap() -> None:
    hygiene = _hygiene_finding("apple.stackexchange.com")
    assert hygiene.points == 0
    assert _imitation_finding("apple.stackexchange.com", has_password=False, young=False) is None
    assert score_caps([*_healthy(), hygiene]) == []


@pytest.mark.parametrize(("host", "has_password", "young"), [
    ("paypal.evil.com", True, False),
    ("paypal.evil.com", False, True),
    ("paypal-login.example.net", False, False),  # bait word in the hostname
    ("paypal.vercel.app", True, False),
    ("securepaypal.com", False, False),  # disguised registrable name needs no second signal
    ("g00gle.com", False, False),
])
def test_brand_imitation_with_a_second_signal_caps_at_35(host: str, has_password: bool, young: bool) -> None:
    finding = _imitation_finding(host, has_password, young)
    assert finding is not None and finding.status == "fail"
    assert compute_score([*_healthy(), finding])[0] == 35
    assert "imitates a known brand" in score_caps([*_healthy(), finding])[0]["reason"]


@pytest.mark.parametrize(("host", "title"), [
    ("pineapple-express.com", "Pineapple Express - Sign in"),
    ("purchasehub.com", "Purchase orders login"),
    ("steamboatresort.com", "Steamboat Resort – Login"),
    ("chasers.io", "Chasers | Sign in"),
    ("mybank.com", "Sign in with Google or Apple"),
    ("mybank.com", "Continue with your Microsoft, Google or Facebook account"),
    ("outlook.live.com", "Outlook – Sign in"),
])
def test_title_that_only_contains_a_brand_substring_is_not_impersonation(host: str, title: str) -> None:
    soup = BeautifulSoup("<input type='password'>", "html.parser")
    assert _impersonation(soup, host, title) == ""


@pytest.mark.parametrize("title", ["PayPal Login", "Sign in to PayPal", "Log in | Chase.com", "Microsoft Outlook - Sign in"])
def test_title_naming_a_brand_as_a_word_is_still_impersonation(title: str) -> None:
    soup = BeautifulSoup("<input type='password'>", "html.parser")
    assert "phishing" in _impersonation(soup, "evil-site.net", title)


@pytest.mark.parametrize("host", ["paypal.xyz", "paypal.com.co", "paypal.co.zz", "paypal.or.id"])
def test_brand_name_under_an_unlisted_suffix_is_not_exempt(host: str) -> None:
    soup = BeautifulSoup("<input type='password'>", "html.parser")
    points, signals = _url_hygiene(f"https://{host}/", registrable_domain(host))
    assert points == 0 and any("impersonates" in s for s in signals)
    assert "phishing" in _impersonation(soup, host, "PayPal Login")


def _scan(monkeypatch, home: FetchResult, age_days: int | None = None) -> Report:
    """Run scan() with every network call replaced."""
    async def fake_fetch(url: str, **kwargs) -> FetchResult:
        return home

    async def fake_tls(host: str) -> dict:
        return {"ok": True, "days_left": 90, "version": "TLSv1.3", "cipher": "X", "issuer": "CA", "ip": "93.184.216.34"}

    async def fake_crawl(*args) -> list:
        return []

    async def fake_reputation(domain: str) -> dict:
        if age_days is None:
            return {}
        return {"age": scanner.reputation.ReputationResult(True, "", "registered recently", {"age_days": age_days})}

    monkeypatch.setattr(scanner, "safe_fetch", fake_fetch)
    monkeypatch.setattr(scanner, "tls_probe", fake_tls)
    monkeypatch.setattr(scanner, "crawl_site", fake_crawl)
    monkeypatch.setattr(scanner.reputation, "gather_reputation", fake_reputation)
    return asyncio.run(scanner.scan(home.url))


def _page(url: str, body: str, hops: list[Hop] | None = None) -> FetchResult:
    return FetchResult(url=url, final_url=url, status=200, content_type="text/html", hops=hops or [],
                       body=f"<html><head><title>Welcome</title></head><body>{body}</body></html>")


def test_scan_reports_redirects_without_the_final_hop(monkeypatch) -> None:
    home = _page("https://www.example.com/", "hi", hops=[
        Hop(url="https://example.com", status=301, location="https://www.example.com/"),
        Hop(url="https://www.example.com/", status=200),
    ])
    report = _scan(monkeypatch, home)
    assert [h["url"] for h in report.redirects] == ["https://example.com"]
    rows = {f.id: f for f in report.findings}
    assert "after 1 redirect(s)" in rows["https"].evidence
    assert rows["redirect-depth"].evidence.startswith("1 redirect(s)")


AKAMAI_CHALLENGE = (
    "<html><body><script>var i = 1796905559; function triggerInterstitialChallenge() {"
    "window.location.replace(window.location.href.replace(/[&?]bm-verify=[^#]*/, ''));}</script></body></html>"
)
CLOUDFLARE_CHALLENGE = (
    "<html><head><title>Just a moment...</title></head><body>Checking your browser."
    "<script src='/cdn-cgi/challenge-platform/h/b/orchestrate/chl_page/v1'></script></body></html>"
)


@pytest.mark.parametrize("body,vendor", [
    (AKAMAI_CHALLENGE, "Akamai"),
    (CLOUDFLARE_CHALLENGE, "Cloudflare"),
    ("<html><body><div id='px-captcha'></div><script src='//captcha.px-cdn.net/x.js'></script></body></html>", "PerimeterX"),
    ("<html><body><script src='https://ct.captcha-delivery.com/c.js'></script></body></html>", "DataDome"),
])
def test_bot_challenge_pages_are_recognised(body: str, vendor: str) -> None:
    assert scanner._bot_challenge(body) == vendor


def test_real_page_carrying_a_challenge_script_is_not_a_challenge() -> None:
    # Cloudflare injects /cdn-cgi/challenge-platform/ into ordinary pages too.
    article = "<p>" + "Our privacy policy explains how we handle your data. " * 40 + "</p>"
    body = f"<html><head><title>Shop</title></head><body>{article}<script src='/cdn-cgi/challenge-platform/scripts/jsd/main.js'></script></body></html>"
    assert scanner._bot_challenge(body) == ""
    assert scanner._bot_challenge("<html><head><title>Hello</title></head><body>Plain page</body></html>") == ""


def test_scan_does_not_score_a_bot_challenge_page(monkeypatch) -> None:
    home = FetchResult(url="https://www.amazon.in/", final_url="https://www.amazon.in/", status=200,
                       content_type="text/html", body=AKAMAI_CHALLENGE)
    report = _scan(monkeypatch, home, age_days=9000)
    rows = {f.id: f for f in report.findings}
    for cid in ("header-hsts", "privacy-page", "title", "description", "org-markup", "trackers"):
        assert rows[cid].status == "unavailable", cid
        assert "bot-check page (Akamai)" in rows[cid].evidence
    assert report.meta["bot_challenge"] == "Akamai"
    assert report.confidence == "low"
    assert not any(f.status == "fail" and f.category in {"headers", "content", "identity"} for f in report.findings)


def test_url_hygiene_runs_even_when_there_is_no_html(monkeypatch) -> None:
    home = FetchResult(url="https://paypa1.com/", final_url="https://paypa1.com/", status=200,
                       content_type="application/json", body="{}")
    rows = {f.id: f for f in _scan(monkeypatch, home).findings}
    assert rows["url-hygiene"].status == "fail"


def test_scan_caps_brand_label_host_only_with_a_second_signal(monkeypatch) -> None:
    bare = _scan(monkeypatch, _page("https://apple.stackexchange.com/", "questions"))
    assert bare.meta["caps"] == []
    assert not any(f.id == "brand-lookalike" for f in bare.findings)

    for kwargs in ({"home": _page("https://paypal.evil.com/", "<input type='password'>")},
                   {"home": _page("https://paypal.evil.com/", "hi"), "age_days": 12}):
        report = _scan(monkeypatch, **kwargs)
        assert report.score <= 35
        assert [c["limit"] for c in report.meta["caps"]] == [35]
        assert any(f.id == "brand-lookalike" for f in report.findings)


@pytest.mark.parametrize(("category", "expected"), [
    ("transport", (2, 16)), ("headers", (5, 12)), ("content", (5, 20)),
    ("identity", (4, 10)), ("privacy", (1, 8)), ("reputation", (5, 18)), ("redirects", (3, 16)),
])
def test_base_ledger_keeps_every_weight_even_if_sources_are_unavailable(monkeypatch, category, expected) -> None:
    report = _scan(monkeypatch, _page("https://example.com/", "Example website"))
    rows = [row for row in report.findings if row.category == category]
    assert (len(rows), sum(row.max_points for row in rows)) == expected
    assert len({row.id for row in report.findings}) == len(report.findings) == 25
    assert sum(row.max_points for row in report.findings) == 100


def test_high_weight_alone_does_not_overstate_confidence() -> None:
    unknown = [
        Finding(check_id, label, "reputation", 0, cap, "unavailable", "no response")
        for _, check_id, label, cap in scanner.BLOCKLIST_CHECKS
    ]
    assert compute_score([*_healthy(), *unknown])[1] == "medium"
    tls = Finding("tls", "TLS", "transport", 0, 8, "unavailable", "no handshake")
    assert compute_score([*_healthy(), tls])[1] == "medium"
    assert compute_score(_healthy(), "no response")[1] == "low"


@pytest.mark.parametrize(("source", "check_id", "label", "cap"), scanner.BLOCKLIST_CHECKS)
def test_each_confirmed_reputation_listing_overrides_other_points(source, check_id, label, cap) -> None:
    finding = Finding(check_id, label, "reputation", 0, cap, "fail", source)
    score, _ = compute_score([Finding("rest", "Other checks", "transport", 100 - cap, 100 - cap, "pass", ""), finding])
    assert score == 20


def test_verified_http_peer_evidence_should_precede_the_tls_fallback(monkeypatch) -> None:
    home = _page("https://example.com/", "Example website")
    home.tls = {"ok": True, "version": "TLSv1.3", "days_left": 90, "issuer": "Fixture CA", "ip": "93.184.216.34"}
    report = _scan(monkeypatch, home)
    row = next(row for row in report.findings if row.id == "tls")
    assert row.status == "pass"
    assert report.meta["tls"]["issuer"] == "Fixture CA"


def test_missing_terminal_http_response_cannot_earn_https_or_redirect_points(monkeypatch) -> None:
    url = "https://example.com/"
    home = FetchResult(url, url, 0, error="Connection timed out", error_kind="timeout")
    rows = {row.id: row for row in _scan(monkeypatch, home).findings}
    for check in ("https", "redirect-depth", "redirect-safety"):
        assert rows[check].status == "unavailable"


def test_error_page_does_not_stand_in_for_requested_html(monkeypatch) -> None:
    home = _page("https://example.com/", "Temporarily unavailable")
    home.status = 503
    rows = {row.id: row for row in _scan(monkeypatch, home).findings}
    for check in ("title", "org-markup", "privacy-page", "trackers"):
        assert rows[check].status == "unavailable"


def test_headers_measure_observed_policy_instead_of_presence() -> None:
    url = "https://example.com/"
    home = FetchResult(url, url, 200, headers={
        "strict-transport-security": "max-age=0",
        "content-security-policy": "report-uri /csp",
        "x-content-type-options": "garbage",
        "referrer-policy": "strict-origin, unsafe-url",
        "x-frame-options": "ALLOW-FROM https://other.example/",
    })
    assert {row.status for row in scanner._header_findings(home, True)} == {"fail"}
    home.headers.update({
        "strict-transport-security": "max-age=31536000; includeSubDomains",
        "content-security-policy": "default-src 'self'; frame-ancestors 'none'",
        "x-content-type-options": "nosniff",
        "referrer-policy": "origin-when-cross-origin, strict-origin-when-cross-origin",
    })
    assert {row.status for row in scanner._header_findings(home, True)} == {"pass"}
    insecure = scanner._header_findings(home, False)
    assert next(row for row in insecure if row.id == "header-hsts").status == "fail"


def test_tracker_uses_host_and_path_boundaries() -> None:
    html = BeautifulSoup("""
    <script src="/search?q=google-analytics.com"></script>
    <script src="https://notdoubleclick.net/tag"></script>
    <script src="https://example.com/facebook.com/tr"></script>
    <script src="//cdn.google-analytics.com/collect"></script>
    <iframe src="https://www.facebook.com/tr?pixel"></iframe>
    <script>let tracker = 'https://cdn.hotjar.com/tag'</script>
    """, "html.parser")
    assert scanner._collect_trackers(html, "https://example.com/") == (
        ["Google Analytics", "Hotjar", "Meta Pixel"], 5,
    )


def test_followup_stages_start_concurrently(monkeypatch) -> None:
    async def run() -> None:
        started = set()
        all_started = asyncio.Event()

        async def finish(name, value):
            started.add(name)
            if len(started) == 3:
                all_started.set()
            await all_started.wait()
            return value

        async def tls(host):
            return await finish("tls", {"ok": True})

        async def crawl(*args):
            return await finish("crawler", [])

        async def reputation(domain):
            return await finish("reputation", {})

        monkeypatch.setattr(scanner, "tls_probe", tls)
        monkeypatch.setattr(scanner, "crawl_site", crawl)
        monkeypatch.setattr(scanner.reputation, "gather_reputation", reputation)
        home = _page("https://example.com/", "Example website")
        result = await asyncio.wait_for(
            scanner._gather_scan_evidence(home, home.url, "example.com", "example.com", True),
            timeout=1,
        )
        assert result == ({"ok": True}, [], {})

    asyncio.run(run())


def test_long_title_uses_its_full_length_for_scoring_but_a_bounded_evidence_preview(monkeypatch):
    html = "<html><title>" + "A" * 5000 + "</title><body>Example</body></html>"
    url = "https://example.com/"
    home = FetchResult(url, url, 200, body=html, content_type="text/html")
    report = _scan(monkeypatch, home)
    title = next(finding for finding in report.findings if finding.id == "title")
    assert title.status == "partial"
    assert "5000 characters" in title.evidence
    assert len(title.evidence) < 320


@pytest.mark.parametrize(("finding", "severity"), [
    (Finding("tls", "TLS certificate", "transport", 0, 8, "fail", ""), "high"),
    (Finding("impersonation", "Brand impersonation", "redirects", 0, 0, "fail", ""), "high"),
    (Finding("blocklist-quad9", "Quad9", "reputation", 0, 2, "fail", ""), "high"),
    (Finding("redirect-safety", "Redirect safety", "redirects", 0, 4, "fail", ""), "medium"),
    (Finding("org-markup", "Organization markup", "identity", 0, 3, "fail", ""), "low"),
    (Finding("trackers", "Third-party trackers", "privacy", 5, 8, "partial", ""), "low"),
])
def test_severity_follows_what_a_failure_risks(finding, severity) -> None:
    # A missing markup tag must not look like a broken certificate in the UI.
    assert scanner._severity(finding) == severity
