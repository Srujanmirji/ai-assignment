from bs4 import BeautifulSoup

from trust_analyzer.safety import FetchResult, Hop
from trust_analyzer.scanner import (
    Finding,
    Report,
    _contact_details,
    _impersonation,
    _redirect_findings,
    _url_hygiene,
    compute_score,
    grade_for,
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
