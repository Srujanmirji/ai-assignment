from trust_analyzer.narrator import ChatSession, _looks_like_url
from trust_analyzer.scanner import Report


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
