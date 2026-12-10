import pytest

from trust_analyzer.narrator import ChatSession, _looks_like_url, extract_url
from trust_analyzer.scanner import Finding, Report, compute_score, grade_for, score_caps


def test_url_detection() -> None:
    assert _looks_like_url("example.com")
    assert _looks_like_url("https://example.com/path")
    assert not _looks_like_url("why the score")


def test_scan_summary_sets_context(report: Report) -> None:
    session = ChatSession()
    text = session.format_scan(report)
    assert "78/100" in text or f"{report.score}/100" in text
    assert session.report is report


def test_follow_up_intents_use_scan_context(report: Report) -> None:
    session = ChatSession()
    session.format_scan(report)
    cases = {
        "why the score?": "explain",
        "what are the issues?": "issues",
        "check the reputation": "reputation",
        "show the redirects": "redirects",
        "which pages did you crawl": "pages",
        "show me the evidence": "evidence",
        "is it safe to use?": "verdict",
    }
    for message, intent in cases.items():
        reply = session.handle(message)
        assert reply is not None, message
        assert reply.intent == intent, message
        assert reply.text.strip()


def test_explain_quotes_the_arithmetic(report: Report) -> None:
    session = ChatSession()
    session.format_scan(report)
    reply = session.handle("why the score")
    assert reply is not None
    assert "Content-Security-Policy" in reply.text


def test_url_after_scan_is_treated_as_new_target(report: Report) -> None:
    session = ChatSession()
    session.format_scan(report)
    assert session.handle("other.example") is None


def test_unknown_question_stays_in_context(report: Report) -> None:
    session = ChatSession()
    session.format_scan(report)
    reply = session.handle("hmm interesting")
    assert reply is not None
    assert "example.com" in reply.text


SCAN = None  # handle() returns None: the caller should scan the URL in the message


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        # verdict must not be hijacked by "hop" inside "shop"
        ("is it safe to shop here?", "verdict"),
        ("Is it safe to use?", "verdict"),
        ("is it safe?", "verdict"),
        ("is example.com safe?", "verdict"),
        ("is https://example.com/ legit", "verdict"),
        # suggested prompts and README phrases
        ("Why this score?", "explain"),
        ("why the score", "explain"),
        ("What are the issues?", "issues"),
        ("issues", "issues"),
        ("Check the reputation", "reputation"),
        ("reputation", "reputation"),
        ("Show the redirects", "redirects"),
        ("redirects", "redirects"),
        ("was I redirected?", "redirects"),
        ("how many hops", "redirects"),
        ("headers", "headers"),
        ("trackers", "trackers"),
        ("any tracker?", "trackers"),
        ("contact", "contact"),
        ("policies", "policies"),
        ("which pages", "pages"),
        ("evidence", "evidence"),
        ("is it impersonating a brand", "identity"),
        # failed checks route to issues; a named topic is more specific
        ("which checks failed", "issues"),
        ("what failed", "issues"),
        ("why did the headers check fail", "headers"),
        # a bare URL/domain is always a new scan, whatever keywords it contains
        ("trustpilot.com", SCAN),
        ("shopify.com", SCAN),
        ("https://trustpilot.com/review/x", SCAN),
        ("Scan example.com", SCAN),
        ("check shopify.com", SCAN),
        ("is trustpilot.com safe?", SCAN),
    ],
)
def test_routing_after_scan(report: Report, message: str, expected: str | None) -> None:
    session = ChatSession()
    session.format_scan(report)
    reply = session.handle(message)
    if expected is SCAN:
        assert reply is None, message
    else:
        assert reply is not None, message
        assert reply.intent == expected, message


@pytest.mark.parametrize(
    ("message", "fragment"),
    [
        ("What do you check?", "Send a domain to scan it"),
        ("help", "Send a domain to scan it"),
        ("hi", "Ready."),
        ("thanks!", "Ready."),
        # "hi" inside "this"/"which" is not a greeting
        ("this is odd", "I can explain the scan"),
        ("which one", "I can explain the scan"),
    ],
)
def test_help_and_small_talk_after_scan(report: Report, message: str, fragment: str) -> None:
    session = ChatSession()
    session.format_scan(report)
    reply = session.handle(message)
    assert reply is not None, message
    assert reply.intent == "chat", message
    assert fragment in reply.text, message


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("example.com", "example.com"),
        ("Scan example.com", "example.com"),
        ("scan https://Example.com/path?q=1", "https://Example.com/path?q=1"),
        ("is trustpilot.com safe?", "trustpilot.com"),
        ("mail me at legal@example.com", None),
        ("why the score", None),
    ],
)
def test_extract_url(message: str, expected: str | None) -> None:
    assert extract_url(message) == expected


def test_scan_request_before_first_scan() -> None:
    session = ChatSession()
    assert session.handle("Scan example.com") is None
    reply = session.handle("What do you check?")
    assert reply is not None and "Send a domain to scan it" in reply.text
    reply = session.handle("is it safe?")
    assert reply is not None and "not scanned" in reply.text


# ---- review regressions -----------------------------------------------------

def _capped(report: Report, finding: Finding) -> ChatSession:
    report.findings.append(finding)
    report.score, report.confidence = compute_score(report.findings)
    report.grade = grade_for(report.score)
    report.meta["caps"] = score_caps(report.findings)
    session = ChatSession()
    session.format_scan(report)
    return session


def test_explain_states_the_cap_instead_of_wrong_arithmetic(report: Report) -> None:
    session = _capped(report, Finding("impersonation", "Brand impersonation", "redirects", 0, 0, "fail",
                                      "Page titled 'PayPal Login' presents a password field"))
    text = session._answer_explain()
    assert not text.startswith("35/100 comes from")
    assert "92/100" in text and "capped at 35" in text
    assert "Brand impersonation: Page titled 'PayPal Login'" in text


def test_explain_without_a_cap_keeps_the_plain_arithmetic(report: Report) -> None:
    session = ChatSession()
    session.format_scan(report)
    assert session._answer_explain().startswith(f"{report.score}/100 comes from 35 of 38 available points")


@pytest.mark.parametrize("finding_id", ["impersonation", "brand-lookalike"])
def test_verdict_names_brand_imitation(report: Report, finding_id: str) -> None:
    session = _capped(report, Finding(finding_id, "Brand", "redirects", 0, 0, "fail", "poses as the 'paypal' brand"))
    text = session._answer_verdict()
    assert "Too little could be verified" not in text
    assert "poses as the 'paypal' brand" in text
    assert "35/100" in text


def test_verdict_mentions_other_caps(report: Report) -> None:
    report.score, report.grade = 30, "F"
    report.meta["caps"] = [{"limit": 30, "reason": "The site could not be reached: timed out"}]
    session = ChatSession()
    session.format_scan(report)
    assert "capped at 30" in session._answer_verdict()


@pytest.mark.parametrize("message", ["legal@example.com", "is legal@example.com a real address?",
                                     "who reads privacy@example.com"])
def test_words_inside_an_email_address_do_not_pick_the_intent(report: Report, message: str) -> None:
    session = ChatSession()
    session.format_scan(report)
    reply = session.handle(message)
    assert reply is not None and reply.intent == "contact", message
