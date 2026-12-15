"""Optional Redis (Upstash REST) backing for chat sessions and AI-answer budgets.

Serverless hosts may answer consecutive requests from different instances, so in-memory
chat state is not enough there. When Redis credentials are present, sessions are written
through to it and AI budgets are counted in it; without them everything stays in memory.
Redis failures never break a request: callers get None/True and carry on locally.
"""
from __future__ import annotations

import logging
import os
from time import monotonic

import httpx

logger = logging.getLogger(__name__)

# Upstash for Redis on the Vercel Marketplace sets KV_REST_API_*; direct Upstash uses UPSTASH_REDIS_REST_*.
URL_VARS = ("KV_REST_API_URL", "UPSTASH_REDIS_REST_URL")
TOKEN_VARS = ("KV_REST_API_TOKEN", "UPSTASH_REDIS_REST_TOKEN")
TIMEOUT = 3.0


class RedisStore:
    def __init__(self, url: str, token: str, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._client = httpx.AsyncClient(
            base_url=url.rstrip("/"), headers={"Authorization": f"Bearer {token}"},
            timeout=TIMEOUT, transport=transport,
        )

    async def _run(self, *commands: list[str | int]) -> list:
        response = await self._client.post("/pipeline", json=list(commands))
        response.raise_for_status()
        results = response.json()
        for item in results:
            if isinstance(item, dict) and "error" in item:
                raise RuntimeError(item["error"])
        return [item.get("result") if isinstance(item, dict) else item for item in results]

    async def get(self, key: str) -> str | None:
        try:
            return (await self._run(["GET", key]))[0]
        except (httpx.HTTPError, RuntimeError, ValueError) as exc:
            logger.warning("redis_get_failed error_type=%s", type(exc).__name__)
            return None

    async def set(self, key: str, value: str, ttl: int) -> None:
        try:
            await self._run(["SET", key, value, "EX", ttl])
        except (httpx.HTTPError, RuntimeError, ValueError) as exc:
            logger.warning("redis_set_failed error_type=%s", type(exc).__name__)

    async def delete(self, key: str) -> None:
        try:
            await self._run(["DEL", key])
        except (httpx.HTTPError, RuntimeError, ValueError) as exc:
            logger.warning("redis_delete_failed error_type=%s", type(exc).__name__)

    async def count(self, key: str, window: int) -> int | None:
        """Increment a fixed-window counter; None when Redis is unreachable."""
        try:
            return int((await self._run(["INCR", key], ["EXPIRE", key, window, "NX"]))[0])
        except (httpx.HTTPError, RuntimeError, ValueError, TypeError) as exc:
            logger.warning("redis_count_failed error_type=%s", type(exc).__name__)
            return None


def redis_from_env() -> RedisStore | None:
    url = next((os.environ[name] for name in URL_VARS if os.environ.get(name)), "")
    token = next((os.environ[name] for name in TOKEN_VARS if os.environ.get(name)), "")
    return RedisStore(url, token) if url and token else None


class AiBudget:
    """Caps an action per visitor and overall (default: AI answers, so one person cannot spend the whole Groq quota).

    Counts live in Redis when available (shared by every instance), otherwise per process.
    Fails open on Redis errors: the answer is then limited only by Groq's own rate limit.
    """

    def __init__(self, redis: RedisStore | None, *, scope: str = "ai", per_visitor: int = 8, visitor_window: int = 600,
                 overall: int = 120, overall_window: int = 3600) -> None:
        self.redis = redis
        self.scope = scope  # keeps separate budgets apart in a shared Redis
        self.limits = (("visitor", per_visitor, visitor_window), ("overall", overall, overall_window))
        self._local: dict[str, tuple[float, int]] = {}

    async def _hit(self, key: str, window: int) -> int:
        if self.redis is not None:
            used = await self.redis.count(f"{self.scope}:{key}", window)
            if used is not None:
                return used
        now = monotonic()
        if len(self._local) > 4096:
            self._local = {k: v for k, v in self._local.items() if v[0] > now}
        expires, used = self._local.get(key, (0.0, 0))
        if expires <= now:
            expires, used = now + window, 0
        self._local[key] = (expires, used + 1)
        return used + 1

    async def allow(self, visitor: str) -> bool:
        """Count one AI answer against both budgets; False when either is spent."""
        for scope, limit, window in self.limits:
            key = f"visitor:{visitor}" if scope == "visitor" else "overall"
            if await self._hit(key, window) > limit:
                return False
        return True

    @property
    def per_visitor_text(self) -> str:
        _, limit, window = self.limits[0]
        return f"{limit} AI answer{'s' if limit != 1 else ''} every {window // 60} minutes"
