import asyncio
import logging
from collections import Counter

import httpx
import pytest
from fastapi.testclient import TestClient

import app as web
from runtime import MAX_BODY_BYTES, Admission, ApiBoundary, Busy


def test_streaming_body_limit_works_without_a_length_header():
    async def run():
        async def handler(_scope, _receive, _send):
            pytest.fail("an oversized body must never reach the API")

        async def body():
            for _ in range(3):
                yield b"x" * (MAX_BODY_BYTES // 2)

        transport = httpx.ASGITransport(app=ApiBoundary(handler))
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            response = await client.post("/api/scan", content=body())
        assert response.status_code == 413
        assert response.headers["cache-control"] == "no-store"

    asyncio.run(run())


def test_same_origin_is_required_when_a_browser_supplies_an_origin():
    client = TestClient(web.app)
    cross_origin = client.post(
        "/api/chat", headers={"Origin": "https://different.example"}, json={"message": "help"}
    )
    assert cross_origin.status_code == 403
    assert "access-control-allow-origin" not in cross_origin.headers
    same_origin = client.post(
        "/api/chat", headers={"Origin": "http://testserver"}, json={"message": "help"}
    )
    assert same_origin.status_code == 200


def test_api_rate_budget_is_keyed_to_transport_peer_and_health_remains_available():
    client = TestClient(ApiBoundary(web.app, requests_per_minute=2))
    for index in range(2):
        reply = client.post(
            "/api/chat", headers={"X-Forwarded-For": f"192.0.2.{index + 1}"}, json={"message": "help"}
        )
        assert reply.status_code == 200
    reply = client.post("/api/chat", headers={"X-Forwarded-For": "192.0.2.12"}, json={"message": "help"})
    assert reply.status_code == 429 and int(reply.headers["Retry-After"]) > 0
    assert client.get("/api/health").status_code == 200


def test_scan_slots_deduplicate_only_in_flight_and_release_after_completion():
    async def run():
        guard = Admission(scan_slots=1)
        entered = asyncio.Event()
        release = asyncio.Event()
        calls = Counter()

        async def perform():
            calls["ran"] += 1
            entered.set()
            await release.wait()
            return "report"

        first = asyncio.create_task(guard.scan("target", perform))
        await entered.wait()
        second = asyncio.create_task(guard.scan("target", perform))
        await asyncio.sleep(0)
        with pytest.raises(Busy, match="scanner is busy"):
            await guard.scan("other", perform)
        release.set()
        assert await asyncio.gather(first, second) == ["report", "report"]
        assert calls["ran"] == 1
        assert await guard.scan("target", perform) == "report"
        assert calls["ran"] == 2

    asyncio.run(run())


def test_cancelled_waiter_does_not_cancel_shared_scan_and_shutdown_releases_slots():
    async def run():
        guard = Admission(scan_slots=1)
        entered = asyncio.Event()

        async def perform():
            entered.set()
            await asyncio.Event().wait()

        first = asyncio.create_task(guard.scan("report", perform))
        await entered.wait()
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        assert "report" in guard.active_scans
        await guard.close()
        assert not guard.active_scans

    asyncio.run(run())


def test_scan_deadline_releases_capacity():
    async def run():
        guard = Admission(scan_slots=1, scan_deadline=0.005)
        with pytest.raises(TimeoutError):
            await guard.scan("blocked", asyncio.Event().wait)
        assert not guard.active_scans

    asyncio.run(run())


def test_auxiliary_limit_is_independent_of_scan_capacity():
    async def run():
        guard = Admission(auxiliary_slots=1)
        entered = asyncio.Event()
        release = asyncio.Event()

        async def perform():
            entered.set()
            await release.wait()
            return "ok"

        task = asyncio.create_task(guard.auxiliary(perform))
        await entered.wait()
        with pytest.raises(Busy, match="service is busy"):
            await guard.auxiliary(perform)
        release.set()
        assert await task == "ok"
        assert await guard.auxiliary(perform) == "ok"

    asyncio.run(run())


def test_anonymous_context_is_not_shared_and_expired_state_is_removed(monkeypatch, report):
    now = 1000.0
    monkeypatch.setattr(web, "sessions", {})
    monkeypatch.setattr(web, "_session_expiry", {})
    monkeypatch.setattr(web, "monotonic", lambda: now)

    async def run():
        nonlocal now
        for shared in (None, "", "default"):
            (await web._session(shared)).set_report(report)
            assert (await web._session(shared)).report is None
        sid = "browser-owned-token"
        (await web._session(sid)).set_report(report)
        assert web._stored_session(sid).report is report
        now += web.SESSION_TTL
        assert web._stored_session(sid) is None
        assert sid not in web.sessions and sid not in web._session_expiry

    asyncio.run(run())


def test_readiness_and_static_security_headers(tmp_path, monkeypatch):
    client = TestClient(web.app)
    response = client.get("/")
    assert response.status_code == 200
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert client.get("/docs").status_code == 200
    assert client.get("/redoc").status_code == 200
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/static/redesign-check/index.html").status_code == 404
    monkeypatch.setattr(web, "DIST", tmp_path)
    assert client.get("/api/ready").status_code == 503
    (tmp_path / "index.html").write_text("dashboard")
    (tmp_path / "assets").mkdir()
    assert client.get("/api/ready").status_code == 200


def test_validation_and_operational_logs_do_not_echo_scan_input(caplog):
    client = TestClient(web.app)
    secret = "fixture-private-value"
    with caplog.at_level(logging.INFO, logger="trust_analyzer.requests"):
        response = client.post("/api/scan", json={"url": [secret]})
    assert response.status_code == 422 and secret not in response.text and secret not in caplog.text
    assert '"route": "/api/scan"' in caplog.text
    assert f'"request_id": "{response.headers["x-request-id"]}"' in caplog.text


def test_scan_capacity_returns_503_with_retry_after_through_fastapi(monkeypatch, report):
    async def run():
        monkeypatch.setattr(web, "admission", Admission(scan_slots=1))
        entered = asyncio.Event()
        release = asyncio.Event()

        async def perform(_url):
            entered.set()
            await release.wait()
            return report

        monkeypatch.setattr(web, "scan", perform)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=web.app), base_url="http://testserver",
        ) as client:
            first = asyncio.create_task(client.post("/api/scan", json={"url": "https://first.example"}))
            try:
                await entered.wait()
                overflow = await client.post("/api/scan", json={"url": "https://second.example"})
                assert overflow.status_code == 503
                assert int(overflow.headers["Retry-After"]) > 0
            finally:
                release.set()
                assert (await first).status_code == 200

    asyncio.run(run())
