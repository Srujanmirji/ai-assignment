import pytest
from fastapi.testclient import TestClient

from trust_analyzer import app as app_module
from trust_analyzer.safety import UnsafeUrl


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
