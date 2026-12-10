"""Bounded admission and request metadata shared by the public API."""
from __future__ import annotations

import asyncio
import json
import logging
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from time import monotonic
from typing import TypeVar
from uuid import uuid4

from starlette.datastructures import URL, Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

T = TypeVar("T")
logger = logging.getLogger("trust_analyzer.requests")

MAX_BODY_BYTES = 16_384
BODY_TIMEOUT = 5
RATE_WINDOW = 60
MAX_CLIENT_BUCKETS = 4096

PAGE_POLICY = (
    "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; "
    "form-action 'self'; img-src 'self' data:; font-src 'self' data:; style-src 'self' 'unsafe-inline'"
)
DOCS_POLICY = PAGE_POLICY + (
    " https://cdn.jsdelivr.net; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
    "worker-src blob:"
)


@dataclass
class Busy(Exception):
    status: int
    message: str
    retry_after: int = 5


class Admission:
    """Reject excess work without building a queue. Share only simultaneous public scans."""

    def __init__(self, *, scan_slots: int = 4, auxiliary_slots: int = 8, scan_deadline: float = 45):
        self.scan_slots = scan_slots
        self.auxiliary_slots = auxiliary_slots
        self.scan_deadline = scan_deadline
        self.active_scans: dict[str, asyncio.Task] = {}
        self.active_auxiliary = 0

    async def scan(self, key: str, perform: Callable[[], Awaitable[T]]) -> T:
        task = self.active_scans.get(key)
        if task is None:
            if len(self.active_scans) >= self.scan_slots:
                raise Busy(503, "The scanner is busy. Try again shortly.")
            task = asyncio.create_task(self._run_scan(key, perform))
            self.active_scans[key] = task
            task.add_done_callback(self._observe_completion)
        return await asyncio.shield(task)

    async def _run_scan(self, key: str, perform: Callable[[], Awaitable[T]]) -> T:
        try:
            async with asyncio.timeout(self.scan_deadline):
                return await perform()
        finally:
            self.active_scans.pop(key, None)

    @staticmethod
    def _observe_completion(task: asyncio.Task) -> None:
        # Every waiter may disconnect while the bounded task is still running.
        if not task.cancelled():
            task.exception()

    async def auxiliary(self, perform: Callable[[], Awaitable[T]]) -> T:
        if self.active_auxiliary >= self.auxiliary_slots:
            raise Busy(503, "The service is busy. Try again shortly.")
        self.active_auxiliary += 1
        try:
            return await perform()
        finally:
            self.active_auxiliary -= 1

    async def close(self) -> None:
        tasks = tuple(self.active_scans.values())
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)


class ApiBoundary:
    """Bound public request bodies and rates before constructing Pydantic models."""

    def __init__(self, app: ASGIApp, *, requests_per_minute: int = 60):
        self.app = app
        self.requests_per_minute = requests_per_minute
        self.clients: OrderedDict[str, tuple[float, int]] = OrderedDict()

    def admit(self, client: str) -> bool:
        now = monotonic()
        while self.clients and next(iter(self.clients.values()))[0] <= now:
            self.clients.popitem(last=False)
        expires, used = self.clients.get(client, (now + RATE_WINDOW, 0))
        if used >= self.requests_per_minute:
            return False
        if used == 0 and len(self.clients) >= MAX_CLIENT_BUCKETS:
            return False
        self.clients[client] = expires, used + 1
        return True

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope["path"]
        api = path.startswith("/api/")
        request_id = uuid4().hex
        started = monotonic()
        status = 500

        async def headers(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                existing = {name.lower() for name, _ in message.get("headers", [])}
                extra = {
                    b"x-request-id": request_id.encode(),
                    b"x-content-type-options": b"nosniff",
                    b"referrer-policy": b"no-referrer",
                    b"x-frame-options": b"DENY",
                    b"permissions-policy": b"camera=(), microphone=(), geolocation=()",
                }
                if path in {"/docs", "/docs/oauth2-redirect", "/redoc"}:
                    extra[b"content-security-policy"] = DOCS_POLICY.encode()
                else:
                    extra[b"content-security-policy"] = PAGE_POLICY.encode()
                if api:
                    extra[b"cache-control"] = b"no-store"
                if scope.get("scheme") == "https":
                    extra[b"strict-transport-security"] = b"max-age=31536000"
                message["headers"] = [*message.get("headers", []), *(
                    (name, value) for name, value in extra.items() if name not in existing
                )]
            await send(message)

        try:
            if api and path not in {"/api/health", "/api/ready"}:
                client = scope.get("client")
                if not self.admit(client[0] if client else "unknown"):
                    await JSONResponse({"error": "Too many requests. Try again shortly.", "kind": "rate_limit"},
                                       429, headers={"Retry-After": str(RATE_WINDOW)})(scope, receive, headers)
                    return
                if scope["method"] == "POST":
                    origin = Headers(scope=scope).get("origin")
                    parsed = URL(scope=scope)
                    if origin is not None and origin != f"{parsed.scheme}://{parsed.netloc}":
                        await JSONResponse({"error": "Use the API from its own site.", "kind": "origin"},
                                           403)(scope, receive, headers)
                        return
                    receive = await self.body(scope, receive, headers)
                    if receive is None:
                        return
            await self.app(scope, receive, headers)
        finally:
            if api:
                route = scope.get("route")
                logger.info("%s", json.dumps({
                    "event": "api_request", "request_id": request_id,
                    "route": getattr(route, "path", "/api/unmatched"),
                    "method": scope["method"], "status": status,
                    "duration_ms": round((monotonic() - started) * 1000, 1),
                }))

    @staticmethod
    async def body(scope: Scope, receive: Receive, send: Send) -> Receive | None:
        length = dict(scope["headers"]).get(b"content-length")
        if length is not None and (not length.isdigit() or len(length) > 12):
            await JSONResponse({"error": "Invalid request size.", "kind": "input"}, 400)(scope, receive, send)
            return None
        if length is not None and int(length) > MAX_BODY_BYTES:
            await JSONResponse({"error": "Request body is too large.", "kind": "input"}, 413)(scope, receive, send)
            return None

        data = bytearray()
        try:
            async with asyncio.timeout(BODY_TIMEOUT):
                while True:
                    message = await receive()
                    if message["type"] == "http.disconnect":
                        return None
                    chunk = message.get("body", b"")
                    if len(chunk) > MAX_BODY_BYTES - len(data):
                        await JSONResponse({"error": "Request body is too large.", "kind": "input"}, 413)(
                            scope, receive, send
                        )
                        return None
                    data.extend(chunk)
                    if not message.get("more_body"):
                        break
        except TimeoutError:
            await JSONResponse({"error": "Request body timed out.", "kind": "input"}, 408)(scope, receive, send)
            return None

        sent = False

        async def replay() -> Message:
            nonlocal sent
            if sent:
                return await receive()
            sent = True
            return {"type": "http.request", "body": bytes(data), "more_body": False}

        return replay
