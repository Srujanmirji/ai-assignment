"""Shareable scan reports: a short unguessable id that maps to a stored report."""
from __future__ import annotations

import json
import secrets
from collections import OrderedDict

from persistence import RedisStore

SHARE_TTL = 30 * 24 * 3600


class ShareStore:
    """Redis when configured (shared by every instance), otherwise a bounded in-memory table."""

    def __init__(self, redis: RedisStore | None, memory_limit: int = 500) -> None:
        self.redis = redis
        self.memory_limit = memory_limit
        self._memory: OrderedDict[str, dict] = OrderedDict()

    async def put(self, report: dict) -> str:
        share_id = secrets.token_urlsafe(8)
        if self.redis is not None:
            await self.redis.set(f"share:{share_id}", json.dumps(report), SHARE_TTL)
        self._memory[share_id] = report
        while len(self._memory) > self.memory_limit:
            self._memory.popitem(last=False)
        return share_id

    async def get(self, share_id: str) -> dict | None:
        if self.redis is not None:
            raw = await self.redis.get(f"share:{share_id}")
            if raw is not None:
                try:
                    return json.loads(raw)
                except ValueError:
                    return None
        return self._memory.get(share_id)
