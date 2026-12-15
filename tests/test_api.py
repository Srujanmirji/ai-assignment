import logging

import pytest
from fastapi.testclient import TestClient

import app as app_module
from safety import UnsafeUrl


@pytest.fixture
def client() -> TestClient:
    return TestClient(app_module.app)


@pytest.fixture
def patched_scan(monkeypatch, report):
    async def fake_scan(url: str):
        return report

    monkeypatch.setattr(app_module, "scan", fake_scan)
    return report


def test_health(client: TestClient) -> None:
    body = client.get("/api/health").json()
    assert body["status"] == "ok"
    assert body["version"] == "2.0.0"


def test_scan_returns_report_and_seeds_session(client: TestClient, patched_scan) -> None:
    res = client.post("/api/scan", json={"url": "example.com", "session_id": "t-scan"})
    assert res.status_code == 200
    body = res.json()
    assert body["domain"] == "example.com"
    assert body["categories"]

    follow = client.post("/api/chat", json={"session_id": "t-scan", "message": "why the score"})
    assert follow.status_code == 200
    assert follow.json()["intent"] == "explain"


def test_scan_rejects_unsafe_url(client: TestClient, monkeypatch) -> None:
    async def blocked(url: str):
        raise UnsafeUrl("Refusing to scan internal host 'localhost'")

    monkeypatch.setattr(app_module, "scan", blocked)
    res = client.post("/api/scan", json={"url": "http://localhost"})
    assert res.status_code == 400
    assert res.json()["kind"] == "blocked"


def test_chat_scans_when_no_context(client: TestClient, patched_scan) -> None:
    res = client.post("/api/chat", json={"session_id": "t-chat", "message": "example.com"})
    assert res.status_code == 200
    body = res.json()
    assert body["report"]["domain"] == "example.com"
    assert "78/100" in body["reply"] or "/100" in body["reply"]


def test_chat_help_needs_no_scan(client: TestClient) -> None:
    body = client.post("/api/chat", json={"session_id": "t-help", "message": "help"}).json()
    assert "domain" in body["reply"].lower()
    assert body["report"] is None


def test_index_is_served(client: TestClient) -> None:
    res = client.get("/")
    assert res.status_code == 200
    assert "Trust Analyzer" in res.text


def test_chat_scans_only_the_url_in_the_message(client: TestClient, monkeypatch, report) -> None:
    seen: list[str] = []

    async def fake_scan(url: str):
        seen.append(url)
        return report

    monkeypatch.setattr(app_module, "scan", fake_scan)
    res = client.post("/api/chat", json={"session_id": "t-extract", "message": "Scan example.com"})
    assert res.status_code == 200
    assert seen == ["https://example.com"]


def test_scan_unexpected_error_is_json_without_internals(client: TestClient, monkeypatch, caplog) -> None:
    async def boom(url: str):
        raise RuntimeError("secret /internal/path")

    monkeypatch.setattr(app_module, "scan", boom)
    with caplog.at_level(logging.ERROR):
        res = client.post("/api/scan", json={"url": "example.com"})
    assert res.status_code == 500
    body = res.json()
    assert body["kind"] == "internal"
    assert "secret" not in body["error"]
    assert "secret /internal/path" not in caplog.text
    assert "scan_failed error_type=RuntimeError" in caplog.text


def test_chat_unexpected_error_does_not_leak_internals(client: TestClient, monkeypatch) -> None:
    async def boom(url: str):
        raise RuntimeError("secret /internal/path")

    monkeypatch.setattr(app_module, "scan", boom)
    res = client.post("/api/chat", json={"session_id": "t-boom", "message": "example.com"})
    assert res.status_code == 500
    assert "secret" not in res.text


def test_full_session_table_evicts_only_the_oldest(client: TestClient, patched_scan, monkeypatch) -> None:
    table = {f"s{i}": app_module.ChatSession() for i in range(app_module.MAX_SESSIONS)}
    monkeypatch.setattr(app_module, "sessions", table)
    client.post("/api/scan", json={"url": "example.com", "session_id": "new-scan"})
    client.post("/api/chat", json={"session_id": "new-chat", "message": "help"})
    assert len(table) == app_module.MAX_SESSIONS
    assert "s0" not in table and "s1" not in table
    assert "s2" in table and "new-scan" in table and "new-chat" in table


class StubAnalyst:
    """Records what the chat asked and answers with a fixed text (or None to fall back)."""

    enabled = True

    def __init__(self, text: str | None) -> None:
        self.text = text
        self.calls: list[tuple] = []

    async def answer(self, report, question, history):
        self.calls.append((report.domain if report else None, question, list(history)))
        return self.text


def test_chat_question_after_scan_is_answered_by_the_analyst(client: TestClient, patched_scan, monkeypatch) -> None:
    stub = StubAnalyst("The analyst says it looks fine.")
    monkeypatch.setattr(app_module, "analyst", stub)
    client.post("/api/scan", json={"url": "example.com", "session_id": "t-ai"})

    first = client.post("/api/chat", json={"session_id": "t-ai", "message": "is it safe?"}).json()
    assert first["reply"] == "The analyst says it looks fine."
    assert first["source"] == "ai"
    assert first["intent"] == "verdict"

    client.post("/api/chat", json={"session_id": "t-ai", "message": "and the headers?"})
    assert stub.calls[1] == ("example.com", "and the headers?", [("is it safe?", "The analyst says it looks fine.")])


def test_chat_falls_back_to_rules_when_the_analyst_cannot_answer(client: TestClient, patched_scan, monkeypatch) -> None:
    monkeypatch.setattr(app_module, "analyst", StubAnalyst(None))
    client.post("/api/scan", json={"url": "example.com", "session_id": "t-rules"})
    body = client.post("/api/chat", json={"session_id": "t-rules", "message": "why the score"}).json()
    assert body["source"] == "rules"
    assert body["intent"] == "explain"
    assert "/100" in body["reply"]


def test_chat_falls_back_when_the_analyst_raises(client: TestClient, patched_scan, monkeypatch, caplog) -> None:
    class Broken:
        enabled = True

        async def answer(self, *args):
            raise RuntimeError("boom")

    monkeypatch.setattr(app_module, "analyst", Broken())
    client.post("/api/scan", json={"url": "example.com", "session_id": "t-broken"})
    with caplog.at_level(logging.WARNING):
        body = client.post("/api/chat", json={"session_id": "t-broken", "message": "why the score"}).json()
    assert body["source"] == "rules"
    assert "boom" not in caplog.text
    assert "analyst_unavailable error_type=RuntimeError" in caplog.text


@pytest.mark.parametrize("message", ["help", "what do you check?", "   "])
def test_help_after_a_scan_never_calls_the_analyst(client: TestClient, patched_scan, monkeypatch, message: str) -> None:
    stub = StubAnalyst("should not be used")
    monkeypatch.setattr(app_module, "analyst", stub)
    client.post("/api/scan", json={"url": "example.com", "session_id": "t-help-ai"})
    body = client.post("/api/chat", json={"session_id": "t-help-ai", "message": message}).json()
    assert body["source"] == "rules"
    assert stub.calls == []


def test_a_new_scan_starts_a_fresh_conversation(client: TestClient, patched_scan, monkeypatch) -> None:
    stub = StubAnalyst("ok")
    monkeypatch.setattr(app_module, "analyst", stub)
    client.post("/api/scan", json={"url": "example.com", "session_id": "t-fresh"})
    client.post("/api/chat", json={"session_id": "t-fresh", "message": "is it safe?"})
    client.post("/api/scan", json={"url": "example.com", "session_id": "t-fresh"})
    client.post("/api/chat", json={"session_id": "t-fresh", "message": "is it safe?"})
    assert stub.calls[1][2] == []


def test_scan_summary_from_chat_stays_rule_based(client: TestClient, patched_scan, monkeypatch) -> None:
    stub = StubAnalyst("should not be used")
    monkeypatch.setattr(app_module, "analyst", stub)
    body = client.post("/api/chat", json={"session_id": "t-sum", "message": "example.com"}).json()
    assert body["source"] == "rules" and body["report"]["domain"] == "example.com"
    assert stub.calls == []


@pytest.mark.parametrize("url", ["https://a..b.com/", "https://exa\tmple.com/", "https://[::1"])
def test_scan_answers_400_for_urls_no_parser_or_resolver_accepts(client: TestClient, url: str) -> None:
    # None of these reaches the network: they fail while being parsed or encoded for DNS.
    res = client.post("/api/scan", json={"url": url})
    assert res.status_code == 400
    assert res.json()["kind"] == "blocked"


def test_saved_scan_chat_keeps_context_after_chat_scan_and_reset(client, patched_scan):
    original = "saved-context"
    body = {"url": "example.com", "session_id": original}
    report = client.post("/api/scan", json=body).json()
    query = {"session_id": original, "scanned_at": report["scanned_at"]}
    response = client.post("/api/chat", json={
        **query, "message": "Scan example.com", "next_scan_session_id": "another-scan",
    })
    assert response.json()["report"]["domain"] == "example.com"
    assert app_module.sessions["another-scan"].report is not None
    response = client.post("/api/chat", json={**query, "message": "Is this website trustworthy?"})
    assert response.json()["intent"] == "verdict"
    assert app_module.sessions[original].history
    assert client.post("/api/chat/reset", json={"session_id": original}).status_code == 204
    assert app_module.sessions[original].history == []
    assert app_module.sessions[original].report is not None
    stale = client.post("/api/chat", json={**query, "scanned_at": "stale", "message": "why the score"})
    assert stale.status_code == 409


def test_favicon_is_session_bound_and_only_serves_images(client, patched_scan, monkeypatch):
    from safety import FetchResult

    session = "favicon-context"
    favicon_url = "https://example.com/favicon.ico"
    data = b"\x00\x00\x01\x00" + b"icon"
    calls = []

    async def fake_fetch(url, **options):
        calls.append((url, options))
        return FetchResult(url, url, 200, body_bytes=data)

    monkeypatch.setattr(app_module, "safe_fetch", fake_fetch)
    assert client.get(f"/api/favicon/{session}").status_code == 404
    assert not calls
    client.post("/api/scan", json={"url": "example.com", "session_id": session})
    response = client.get(f"/api/favicon/{session}")
    assert response.content == data
    assert response.headers["content-type"] == "image/x-icon"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert calls[0][0] == favicon_url
    assert calls[0][1]["binary"]
    data = b"<html>not an image</html>"
    assert client.get(f"/api/favicon/{session}").status_code == 404


def test_greeting_without_any_scan_is_answered_by_the_analyst(client: TestClient, monkeypatch) -> None:
    stub = StubAnalyst("Hi! Send me a domain and I will scan it.")
    monkeypatch.setattr(app_module, "analyst", stub)

    body = client.post("/api/chat", json={"session_id": "t-hello", "message": "hi"}).json()

    assert body["reply"] == "Hi! Send me a domain and I will scan it."
    assert body["source"] == "ai"
    assert stub.calls == [(None, "hi", [])]
