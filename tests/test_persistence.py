import json

import httpx
import pytest
from fastapi.testclient import TestClient

import app as app_module
from narrator import ChatSession
from persistence import AiBudget, RedisStore, redis_from_env
from scanner import Report


pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


class FakeRedis:
    """Same surface as RedisStore, backed by a dict, to stand in for a shared Redis."""

    def __init__(self) -> None:
        self.data: dict[str, str] = {}
        self.counters: dict[str, int] = {}

    async def get(self, key):
        return self.data.get(key)

    async def set(self, key, value, ttl):
        self.data[key] = value

    async def delete(self, key):
        self.data.pop(key, None)

    async def count(self, key, window):
        self.counters[key] = self.counters.get(key, 0) + 1
        return self.counters[key]


def upstash(handler) -> RedisStore:
    return RedisStore("https://redis.example", "secret", transport=httpx.MockTransport(handler))


async def test_store_speaks_the_upstash_pipeline_protocol():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, request.headers["authorization"], json.loads(request.content)))
        return httpx.Response(200, json=[{"result": "OK"}])

    await upstash(handler).set("chat:abc", "payload", 3600)
    assert seen == [("/pipeline", "Bearer secret", [["SET", "chat:abc", "payload", "EX", 3600]])]


async def test_store_reads_and_counts():
    def handler(request: httpx.Request) -> httpx.Response:
        commands = json.loads(request.content)
        if commands[0][0] == "GET":
            return httpx.Response(200, json=[{"result": "stored"}])
        return httpx.Response(200, json=[{"result": 3}, {"result": 1}])

    store = upstash(handler)
    assert await store.get("k") == "stored"
    assert await store.count("k", 60) == 3


@pytest.mark.parametrize("response", [
    httpx.Response(500, text="boom"),
    httpx.Response(200, json=[{"error": "WRONGTYPE"}]),
    httpx.Response(200, text="not json"),
])
async def test_store_failures_degrade_to_none_instead_of_raising(response):
    store = upstash(lambda request: response)
    assert await store.get("k") is None
    assert await store.count("k", 60) is None
    await store.set("k", "v", 60)
    await store.delete("k")


def test_redis_is_configured_from_either_vercel_or_upstash_variables(monkeypatch):
    for name in ("KV_REST_API_URL", "KV_REST_API_TOKEN", "UPSTASH_REDIS_REST_URL", "UPSTASH_REDIS_REST_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    assert redis_from_env() is None
    monkeypatch.setenv("KV_REST_API_URL", "https://r.example")
    assert redis_from_env() is None  # a URL without a token is not usable
    monkeypatch.setenv("KV_REST_API_TOKEN", "t")
    assert redis_from_env() is not None


async def test_budget_limits_each_visitor_separately():
    budget = AiBudget(None, per_visitor=2)
    assert [await budget.allow("a") for _ in range(3)] == [True, True, False]
    assert await budget.allow("b") is True


async def test_budget_has_an_overall_cap_across_visitors():
    budget = AiBudget(None, per_visitor=5, overall=2)
    assert [await budget.allow(v) for v in "abc"] == [True, True, False]


async def test_budget_counts_in_shared_redis_when_available():
    redis = FakeRedis()
    budget = AiBudget(redis, per_visitor=1)
    assert await budget.allow("a") is True
    assert await AiBudget(redis, per_visitor=1).allow("a") is False  # another instance sees the same count


async def test_budget_falls_back_to_local_counting_when_redis_is_down():
    class Down(FakeRedis):
        async def count(self, key, window):
            return None

    budget = AiBudget(Down(), per_visitor=1)
    assert [await budget.allow("a") for _ in range(2)] == [True, False]


def test_chat_session_survives_serialisation(report):
    session = ChatSession()
    session.set_report(report)
    session.remember("is it safe?", "Mostly.")
    restored = ChatSession.from_dict(json.loads(json.dumps(session.to_dict())))
    assert restored.history == [("is it safe?", "Mostly.")]
    assert restored.report == report
    assert isinstance(restored.report, Report)
    assert restored.format_scan(restored.report) == session.format_scan(report)


def test_empty_chat_session_serialises():
    assert ChatSession.from_dict(ChatSession().to_dict()).report is None


@pytest.fixture
def shared_redis(monkeypatch, patched_scan):
    redis = FakeRedis()
    monkeypatch.setattr(app_module, "redis", redis)
    monkeypatch.setattr(app_module, "sessions", {})
    monkeypatch.setattr(app_module, "_session_expiry", {})
    return redis


@pytest.fixture
def patched_scan(monkeypatch, report):
    async def fake_scan(url: str):
        return report

    monkeypatch.setattr(app_module, "scan", fake_scan)
    return report


@pytest.fixture
def client() -> TestClient:
    return TestClient(app_module.app)


def forget_this_instance(monkeypatch):
    """Simulate the next request landing on a fresh serverless instance."""
    monkeypatch.setattr(app_module, "sessions", {})
    monkeypatch.setattr(app_module, "_session_expiry", {})


def test_chat_continues_on_a_fresh_instance(client, shared_redis, monkeypatch):
    scanned = client.post("/api/scan", json={"url": "example.com", "session_id": "s1"}).json()
    forget_this_instance(monkeypatch)
    reply = client.post("/api/chat", json={"session_id": "s1", "scanned_at": scanned["scanned_at"], "message": "why the score"})
    assert reply.status_code == 200
    assert reply.json()["intent"] == "explain"


def test_history_and_reset_are_shared_across_instances(client, shared_redis, monkeypatch):
    scanned = client.post("/api/scan", json={"url": "example.com", "session_id": "s2"}).json()
    query = {"session_id": "s2", "scanned_at": scanned["scanned_at"]}
    client.post("/api/chat", json={**query, "message": "Is this website trustworthy?"})
    forget_this_instance(monkeypatch)
    assert json.loads(shared_redis.data["chat:s2"])["history"]
    assert client.post("/api/chat/reset", json={"session_id": "s2"}).status_code == 204
    assert json.loads(shared_redis.data["chat:s2"])["history"] == []


def test_favicon_lookup_finds_a_session_stored_elsewhere(client, shared_redis, monkeypatch):
    client.post("/api/scan", json={"url": "example.com", "session_id": "s3"})
    forget_this_instance(monkeypatch)
    # Past the session lookup the route tries the network; reaching it at all proves the session was found.
    async def no_network(*args, **kwargs):
        raise TimeoutError

    monkeypatch.setattr(app_module.admission, "auxiliary", no_network)
    assert client.get("/api/favicon/s3").status_code == 404
    assert "s3" in app_module.sessions


class CountingAnalyst:
    enabled = True

    def __init__(self) -> None:
        self.calls = 0

    async def answer(self, report, question, history):
        self.calls += 1
        return "AI answer"


def test_spent_budget_serves_the_built_in_answer_and_says_why(client, patched_scan, monkeypatch):
    analyst = CountingAnalyst()
    monkeypatch.setattr(app_module, "analyst", analyst)
    monkeypatch.setattr(app_module, "ai_budget", AiBudget(None, per_visitor=1))
    scanned = client.post("/api/scan", json={"url": "example.com", "session_id": "b1"}).json()
    body = {"session_id": "b1", "scanned_at": scanned["scanned_at"], "message": "Is this website trustworthy?"}
    first = client.post("/api/chat", json=body).json()
    second = client.post("/api/chat", json=body).json()
    assert (first["source"], first.get("notice")) == ("ai", None)
    assert second["source"] == "rules"
    assert "1 AI answer every 10 minutes" in second["notice"]
    assert analyst.calls == 1
