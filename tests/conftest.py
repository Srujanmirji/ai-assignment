import pytest

from scanner import Finding, Report, compute_score, grade_for


@pytest.fixture
def findings() -> list[Finding]:
    return [
        Finding("https", "HTTPS", "transport", 8, 8, "pass", "Final URL is https://example.com"),
        Finding("tls", "TLS certificate", "transport", 8, 8, "pass", "TLSv1.3, valid for 200 days"),
        Finding("header-csp", "Content-Security-Policy", "headers", 0, 3, "fail", "content-security-policy absent",
                "Send the Content-Security-Policy header."),
        Finding("header-hsts", "Strict-Transport-Security", "headers", 4, 4, "pass", "strict-transport-security: max-age=31536000"),
        Finding("privacy-page", "Privacy policy", "content", 7, 7, "pass", "https://example.com/privacy (HTTP 200)"),
        Finding("contact-details", "Contact details", "content", 2, 2, "pass", "Found email legal@example.com"),
        Finding("domain-age", "Domain age", "reputation", 0, 8, "unavailable", "RDAP did not answer"),
        Finding("url-hygiene", "URL hygiene", "redirects", 6, 6, "pass", "Final host example.com shows no bait"),
    ]


@pytest.fixture
def report(findings: list[Finding]) -> Report:
    score, confidence = compute_score(findings)
    return Report(
        url="https://example.com",
        final_url="https://example.com/",
        host="example.com",
        domain="example.com",
        score=score,
        grade=grade_for(score),
        reachable=True,
        confidence=confidence,
        findings=findings,
        redirects=[],
        pages=[
            {
                "url": "https://example.com/privacy",
                "kind": "privacy",
                "status": 200,
                "title": "Privacy",
                "chars": 2400,
                "error": None,
                "discovered_via": "link",
            }
        ],
        meta={
            "tls": {"ok": True, "version": "TLSv1.3", "issuer": "Example CA", "days_left": 200, "error": ""},
            "contact": {"emails": ["legal@example.com"], "phones": [], "addresses": []},
            "trackers": [],
            "reputation": {"age": {"available": False, "summary": "Domain age unavailable", "evidence": "RDAP did not answer", "data": {}}},
            "home": {"status": 200, "error": None, "resolved_ip": "93.184.216.34", "content_type": "text/html"},
        },
        scanned_at="2026-12-10T10:00:00+00:00",
        duration_ms=1800,
    )


@pytest.fixture(autouse=True)
def no_real_analyst(monkeypatch):
    """Keep every test offline: the app's analyst never calls Groq unless a test swaps in a stub."""
    import app

    class Off:
        enabled = False

        async def answer(self, report, question, history):
            return None

    monkeypatch.setattr(app, "analyst", Off(), raising=False)


@pytest.fixture(autouse=True)
def fresh_rate_limit():
    """The app's per-client request budget is shared by every test in the process; start each test with it full."""
    import app
    from runtime import ApiBoundary

    def reset() -> None:
        layer = getattr(app.app, "middleware_stack", None)
        while layer is not None and not isinstance(layer, ApiBoundary):
            layer = getattr(layer, "app", None)
        if layer is not None:
            layer.clients.clear()

    reset()
    yield
    reset()
