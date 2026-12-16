import pytest

from share import ShareStore

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


class FakeRedis:
    def __init__(self):
        self.data = {}
        self.ttls = {}

    async def get(self, key):
        return self.data.get(key)

    async def set(self, key, value, ttl):
        self.data[key], self.ttls[key] = value, ttl

    async def delete(self, key):
        self.data.pop(key, None)


async def test_round_trip_in_memory():
    store = ShareStore(None)
    share_id = await store.put({"domain": "example.com"})
    assert await store.get(share_id) == {"domain": "example.com"}
    assert await store.get("nope") is None


async def test_ids_are_unguessable_and_distinct():
    store = ShareStore(None)
    ids = {await store.put({"n": n}) for n in range(20)}
    assert len(ids) == 20 and all(len(i) >= 10 for i in ids)


async def test_memory_store_is_bounded():
    store = ShareStore(None, memory_limit=3)
    first = await store.put({"n": 0})
    for n in range(1, 5):
        await store.put({"n": n})
    assert await store.get(first) is None


async def test_redis_keeps_reports_for_thirty_days():
    redis = FakeRedis()
    share_id = await ShareStore(redis).put({"domain": "example.com"})
    assert redis.ttls[f"share:{share_id}"] == 30 * 24 * 3600
    assert await ShareStore(redis).get(share_id) == {"domain": "example.com"}


async def test_unreadable_stored_data_is_treated_as_missing():
    redis = FakeRedis()
    redis.data["share:abc"] = "{not json"
    assert await ShareStore(redis).get("abc") is None


async def test_ids_only_use_url_safe_characters():
    import re
    assert re.fullmatch(r"[A-Za-z0-9_-]+", await ShareStore(None).put({}))


async def test_a_redis_miss_falls_back_to_the_local_copy():
    redis = FakeRedis()
    store = ShareStore(redis)
    share_id = await store.put({"domain": "example.com"})
    redis.data.clear()
    assert await store.get(share_id) == {"domain": "example.com"}
