import pytest
from fastapi.testclient import TestClient

import app as app_module
from persistence import AiBudget
from safety import UnsafeUrl


@pytest.fixture
def client() -> TestClient:
    return TestClient(app_module.app)


@pytest.fixture
def patched_scan(monkeypatch, report):
    async def fake_scan(url: str):
        if "bad" in url:
            raise UnsafeUrl("Refusing to scan internal host 'bad'")
        return report

    monkeypatch.setattr(app_module, "scan", fake_scan)
    monkeypatch.setattr(app_module, "shares", app_module.ShareStore(None))
    return report


def ask(client, session, report, message):
    return client.post("/api/chat", json={"session_id": session, "scanned_at": report["scanned_at"], "message": message}).json()


# --- message link check -----------------------------------------------------------------------------

def test_links_endpoint_scans_each_site_and_gives_each_its_own_chat_session(client, patched_scan):
    body = client.post("/api/links", json={"text": "Pay at https://pay.example.net/x or visit help.example.org"}).json()
    assert [r["ok"] for r in body["results"]] == [True, True]
    first = body["results"][0]
    assert first["report"]["domain"] == "example.com" and first["session"]
    assert ask(client, first["session"], first["report"], "why the score")["intent"] == "explain"


def test_links_endpoint_reports_per_link_failures_without_failing_the_rest(client, patched_scan):
    body = client.post("/api/links", json={"text": "https://ok.example.net and http://bad.example.org"}).json()
    assert [r["ok"] for r in body["results"]] == [True, False]
    assert body["results"][1]["kind"] == "blocked"


def test_links_endpoint_needs_a_link(client, patched_scan):
    res = client.post("/api/links", json={"text": "Your account is locked, act now"})
    assert res.status_code == 400 and res.json()["kind"] == "input"


def test_links_endpoint_scans_at_most_five_and_says_how_many_were_left_out(client, patched_scan):
    text = " ".join(f"https://s{i}.example.net/" for i in range(8))
    body = client.post("/api/links", json={"text": text}).json()
    assert len(body["results"]) == 5 and body["skipped"] == 3


# --- compare ----------------------------------------------------------------------------------------

def test_compare_returns_both_reports_and_a_comparison(client, patched_scan):
    body = client.post("/api/compare", json={"a": "a.example.com", "b": "b.example.org"}).json()
    assert body["a"]["report"]["domain"] == body["b"]["report"]["domain"] == "example.com"
    assert body["a"]["session"] != body["b"]["session"]
    assert body["comparison"]["winner"] == "tie"


def test_compare_names_the_side_that_could_not_be_scanned(client, patched_scan):
    res = client.post("/api/compare", json={"a": "a.example.com", "b": "bad.example.org"})
    assert res.status_code == 400
    assert "second" in res.json()["error"].lower()


# --- share ------------------------------------------------------------------------------------------

def test_share_round_trip_gives_a_fresh_chat_session(client, patched_scan):
    scanned = client.post("/api/scan", json={"url": "example.com", "session_id": "sh1"}).json()
    made = client.post("/api/share", json={"session_id": "sh1", "scanned_at": scanned["scanned_at"]}).json()
    assert made["path"] == f"/r/{made['id']}"
    opened = client.get(f"/api/share/{made['id']}").json()
    assert opened["report"]["domain"] == "example.com" and opened["session"] != "sh1"
    assert ask(client, opened["session"], opened["report"], "why the score")["intent"] == "explain"


def test_share_refuses_a_scan_the_session_does_not_hold(client, patched_scan):
    client.post("/api/scan", json={"url": "example.com", "session_id": "sh2"})
    res = client.post("/api/share", json={"session_id": "sh2", "scanned_at": "something-else"})
    assert res.status_code == 409


@pytest.mark.parametrize("share_id", ["missing1234", "x", "../../etc/passwd"])
def test_unknown_or_malformed_share_ids_are_404(client, patched_scan, share_id):
    assert client.get(f"/api/share/{share_id}").status_code == 404


def test_shared_link_serves_the_app_shell(client, patched_scan):
    assert client.get("/r/abc12345").status_code == 200


def test_creating_share_links_is_rate_limited(client, patched_scan, monkeypatch):
    monkeypatch.setattr(app_module, "share_budget", AiBudget(None, scope="share", per_visitor=1))
    scanned = client.post("/api/scan", json={"url": "example.com", "session_id": "sh3"}).json()
    body = {"session_id": "sh3", "scanned_at": scanned["scanned_at"]}
    assert client.post("/api/share", json=body).status_code == 200
    assert client.post("/api/share", json=body).status_code == 429


# --- chat actions -----------------------------------------------------------------------------------

def test_chat_can_share_the_current_report(client, patched_scan):
    scanned = client.post("/api/scan", json={"url": "example.com", "session_id": "ca1"}).json()
    body = ask(client, "ca1", scanned, "share this")
    assert body["intent"] == "action" and body["share_path"].startswith("/r/")


def test_chat_can_compare_two_sites(client, patched_scan):
    scanned = client.post("/api/scan", json={"url": "example.com", "session_id": "ca2"}).json()
    body = ask(client, "ca2", scanned, "compare a.example.com and b.example.org")
    assert body["intent"] == "action" and body["compare"]["comparison"]["winner"] == "tie"
    assert "same score" in body["reply"]


def test_chat_checks_every_link_in_a_pasted_message(client, patched_scan):
    scanned = client.post("/api/scan", json={"url": "example.com", "session_id": "ca3"}).json()
    body = ask(client, "ca3", scanned, "is this text real? pay.example.net/x and help.example.org/y")
    assert len(body["links"]) == 2 and "2 links" in body["reply"]


def test_chat_can_rescan_the_current_site(client, patched_scan):
    scanned = client.post("/api/scan", json={"url": "example.com", "session_id": "ca4"}).json()
    body = ask(client, "ca4", scanned, "rescan")
    assert body["report"]["domain"] == "example.com"


def test_links_endpoint_rejects_oversized_text(client, patched_scan):
    assert client.post("/api/links", json={"text": "a" * 4001}).status_code == 422


def test_compare_needs_both_sites(client, patched_scan):
    assert client.post("/api/compare", json={"a": "example.com"}).status_code == 422


def test_share_refuses_an_unknown_session(client, patched_scan):
    res = client.post("/api/share", json={"session_id": "never-existed", "scanned_at": "now"})
    assert res.status_code == 409
