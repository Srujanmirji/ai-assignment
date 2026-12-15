"""FastAPI app: scanner API, chat API and the React dashboard."""

from __future__ import annotations

import asyncio
import json
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from time import monotonic
from urllib.parse import urljoin

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.docs import (
    get_redoc_html,
    get_swagger_ui_html,
    get_swagger_ui_oauth2_redirect_html,
)
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from analyst import Analyst
from narrator import ChatSession, extract_url
import pages
from persistence import AiBudget, redis_from_env
from runtime import Admission, ApiBoundary, Busy
from safety import UnsafeUrl, safe_fetch, validate_url
from scanner import Report, scan

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"
DIST = STATIC / "dist"

admission = Admission()


@asynccontextmanager
async def lifespan(_: FastAPI):
    expiry = asyncio.create_task(_purge_sessions())
    try:
        yield
    finally:
        expiry.cancel()
        await asyncio.gather(expiry, return_exceptions=True)
        await admission.close()


app = FastAPI(
    title="AI Website Trust Analyzer", version="2.0.0", lifespan=lifespan,
    docs_url=None, redoc_url=None,
)
app.add_middleware(ApiBoundary)
app.mount("/assets", StaticFiles(directory=DIST / "assets", check_dir=False), name="assets")


logger = logging.getLogger(__name__)

MAX_SESSIONS = 500
SESSION_TTL = 60 * 60
sessions: dict[str, ChatSession] = {}
analyst = Analyst()
_session_expiry: dict[str, float] = {}
# Shared store for hosts whose requests can land on different instances (see persistence.py).
redis = redis_from_env()
ai_budget = AiBudget(redis)


def _stored_session(session_id: str) -> ChatSession | None:
    session = sessions.get(session_id)
    if _session_expiry.get(session_id, 0) <= monotonic():
        sessions.pop(session_id, None)
        _session_expiry.pop(session_id, None)
        return None
    return session


async def _purge_sessions() -> None:
    while True:
        await asyncio.sleep(60)
        now = monotonic()
        for session_id, expires in tuple(_session_expiry.items()):
            if expires <= now:
                _stored_session(session_id)


def _adopt(session_id: str, session: ChatSession) -> ChatSession:
    while len(sessions) >= MAX_SESSIONS and session_id not in sessions:
        oldest = next(iter(sessions))
        del sessions[oldest]
        _session_expiry.pop(oldest, None)
    sessions[session_id] = session
    _session_expiry[session_id] = monotonic() + SESSION_TTL
    return session


def _is_stored_id(session_id: str | None) -> bool:
    return bool(session_id) and session_id != "default"


async def _load(session_id: str) -> ChatSession | None:
    """The stored session. With a shared store it is read fresh, so every instance agrees."""
    if redis is not None:
        raw = await redis.get(f"chat:{session_id}")
        if raw is not None:
            try:
                return _adopt(session_id, ChatSession.from_dict(json.loads(raw)))
            except (ValueError, KeyError, TypeError):
                logger.warning("stored_session_unreadable")
    return _stored_session(session_id)


async def _persist(session_id: str | None, session: ChatSession) -> None:
    if redis is not None and _is_stored_id(session_id):
        await redis.set(f"chat:{session_id}", json.dumps(session.to_dict()), SESSION_TTL)


async def _session(session_id: str | None) -> ChatSession:
    if not _is_stored_id(session_id):
        return ChatSession()
    return await _load(session_id) or _adopt(session_id, ChatSession())


def _visitor(request: Request) -> str:
    # Vercel's edge sets this header itself; elsewhere it could be spoofed, so only trust it there.
    forwarded = request.headers.get("x-vercel-forwarded-for") if os.environ.get("VERCEL") else None
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


async def _scan(raw_url: str) -> Report:
    url = validate_url(raw_url)
    wire = httpx.URL(url).copy_with(fragment=None)
    canonical = str(wire)
    # The explicit root slash has identical wire semantics.
    return await admission.scan(canonical.removesuffix("/") if wire.raw_path == b"/" else canonical,
                                lambda: scan(canonical))


@app.exception_handler(Busy)
async def busy_response(_: Request, exc: Busy) -> JSONResponse:
    return JSONResponse(
        {"error": exc.message, "kind": "capacity"}, exc.status,
        headers={"Retry-After": str(exc.retry_after)},
    )


@app.exception_handler(RequestValidationError)
async def invalid_request(_: Request, __: RequestValidationError) -> JSONResponse:
    return JSONResponse({"error": "Check the request fields and try again.", "kind": "input"}, 422)


class ChatIn(BaseModel):
    session_id: str | None = Field(default=None, max_length=64)
    message: str = Field(max_length=2048)
    scanned_at: str | None = Field(default=None, max_length=64)
    next_scan_session_id: str | None = Field(default=None, max_length=64)


class ChatOut(BaseModel):
    reply: str
    intent: str = "chat"
    report: dict | None = None
    source: str = "rules"  # "ai" when the Groq analyst wrote the reply
    notice: str | None = None  # why an answer is built-in when the AI was expected


class ChatResetIn(BaseModel):
    session_id: str = Field(max_length=64)


class ScanIn(BaseModel):
    url: str = Field(max_length=2048)
    session_id: str | None = Field(default=None, max_length=64)


def _error_text(exc: Exception) -> str:
    return f"{exc}" if isinstance(exc, UnsafeUrl) else exc.__class__.__name__


@app.get("/static/{filename}", include_in_schema=False)
async def legacy_asset(filename: str) -> FileResponse:
    if filename not in {"app.js", "style.css", "index.html"}:
        raise HTTPException(status_code=404)
    return FileResponse(STATIC / filename)


@app.get("/docs", include_in_schema=False)
async def swagger():
    return get_swagger_ui_html(
        openapi_url="/openapi.json", title=f"{app.title} - API documentation",
        oauth2_redirect_url="/docs/oauth2-redirect", swagger_favicon_url="data:,",
    )


@app.get("/docs/oauth2-redirect", include_in_schema=False)
async def swagger_oauth_redirect():
    return get_swagger_ui_oauth2_redirect_html()


@app.get("/redoc", include_in_schema=False)
async def redoc():
    return get_redoc_html(
        openapi_url="/openapi.json", title=f"{app.title} - ReDoc",
        with_google_fonts=False, redoc_favicon_url="data:,",
    )


@app.get("/")
async def index() -> FileResponse:
    for candidate in (DIST / "index.html", STATIC / "index.html"):
        if candidate.exists():
            return FileResponse(candidate)
    raise HTTPException(status_code=500, detail="No frontend build found")


def _policy_page(kind: str):
    async def serve() -> HTMLResponse:
        return HTMLResponse(pages.render(kind))
    return serve


for _kind in pages.PAGES:
    app.add_api_route(f"/{_kind}", _policy_page(_kind), methods=["GET"], include_in_schema=False)


@app.get("/api/health")
async def health() -> JSONResponse:
    return JSONResponse({"status": "ok", "version": app.version, "frontend": (DIST / "index.html").exists()})


@app.get("/api/ready")
async def readiness() -> JSONResponse:
    ready = (DIST / "index.html").is_file() and (DIST / "assets").is_dir()
    return JSONResponse({"status": "ready" if ready else "unready"}, 200 if ready else 503)


@app.post("/api/scan")
async def scan_endpoint(body: ScanIn) -> JSONResponse:
    try:
        report = await _scan(body.url)
    except UnsafeUrl as exc:
        return JSONResponse({"error": _error_text(exc), "kind": "blocked"}, status_code=400)
    except Busy:
        raise
    except TimeoutError:
        return JSONResponse({"error": "The scan reached its time limit. Try again.", "kind": "timeout"}, 504)
    except (httpx.HTTPError, OSError) as exc:
        return JSONResponse({"error": f"Network failure: {_error_text(exc)}", "kind": "network"}, status_code=502)
    except Exception as exc:  # noqa: BLE001 - API boundary redacts unexpected errors
        logger.error("scan_failed error_type=%s", type(exc).__name__)
        return JSONResponse({"error": "The scan failed unexpectedly. Try again.", "kind": "internal"}, status_code=500)
    # A dashboard scan becomes the chat session's context, so follow-up questions
    # answer from the report the user is looking at instead of asking for a URL.
    session = await _session(body.session_id)
    session.set_report(report)
    await _persist(body.session_id, session)
    return JSONResponse(report.as_dict())


@app.get("/api/favicon/{session_id}")
async def favicon(session_id: str) -> Response:
    session = await _load(session_id)
    if session is None or session.report is None or not session.report.reachable:
        raise HTTPException(status_code=404)
    try:
        async with asyncio.timeout(4):
            result = await admission.auxiliary(lambda: safe_fetch(
                urljoin(session.report.final_url, "/favicon.ico"),
                max_redirects=2, max_bytes=131_072, accept="image/*", binary=True,
            ))
    except TimeoutError:
        raise HTTPException(status_code=404) from None
    data = result.body_bytes
    if result.error or result.status != 200:
        raise HTTPException(status_code=404)
    if data.startswith(b"\x00\x00\x01\x00"):
        media_type = "image/x-icon"
    elif data.startswith(b"\x89PNG\r\n\x1a\n"):
        media_type = "image/png"
    elif data.startswith(b"\xff\xd8\xff"):
        media_type = "image/jpeg"
    elif data.startswith((b"GIF87a", b"GIF89a")):
        media_type = "image/gif"
    elif data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        media_type = "image/webp"
    else:
        raise HTTPException(status_code=404)
    return Response(data, media_type=media_type, headers={
        "Cache-Control": "private, max-age=300",
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; sandbox",
    })


@app.post("/api/chat/reset", status_code=204)
async def reset_chat(body: ChatResetIn) -> Response:
    session = await _load(body.session_id)
    if session is not None:
        session.clear_history()
        await _persist(body.session_id, session)
    return Response(status_code=204)


async def _ask_analyst(report: Report | None, question: str, history: list[tuple[str, str]]) -> str | None:
    """The Groq analyst's answer, or None so the rule-based reply is used instead."""
    try:
        async with asyncio.timeout(20):
            return await admission.auxiliary(lambda: analyst.answer(report, question, history))
    except Exception as exc:  # noqa: BLE001 - preserve deterministic fallback
        logger.warning("analyst_unavailable error_type=%s", type(exc).__name__)
        return None


@app.post("/api/chat", response_model=ChatOut)
async def chat(body: ChatIn, request: Request) -> ChatOut:
    if body.scanned_at:
        session = await _load(body.session_id) if body.session_id else None
        if session is None or session.report is None or body.scanned_at != session.report.scanned_at:
            raise HTTPException(status_code=409, detail="This scan’s assistant session has expired. Rescan to ask questions about it.")
    else:
        session = await _session(body.session_id)

    reply = session.handle(body.message)
    await _persist(body.session_id, session)
    if reply is not None:
        if reply.intent == "help" or not reply.allow_analysis:
            return ChatOut(reply=reply.text, intent=reply.intent)
        question = body.message.strip()
        report_context = session.report
        history = list(session.history)
        text, notice = None, None
        if not analyst.enabled:
            pass
        elif await ai_budget.allow(_visitor(request)):
            text = await _ask_analyst(report_context, question, history)
        else:
            notice = f"AI answers are limited to {ai_budget.per_visitor_text}. This is a built-in answer."
        source = "ai"
        if text is None:
            text, source = reply.text, "rules"
        if session.report is report_context and session.history == history:
            session.remember(question, text)
            await _persist(body.session_id, session)
        return ChatOut(reply=text, intent=reply.intent, source=source, notice=notice)

    try:
        report = await _scan(extract_url(body.message) or body.message)
    except UnsafeUrl as exc:
        return ChatOut(reply=f"{_error_text(exc)}. Send a public domain like `example.com`.", intent="blocked")
    except Busy:
        raise
    except TimeoutError:
        return ChatOut(reply="The scan reached its time limit. Try again.", intent="error")
    except (httpx.HTTPError, OSError) as exc:
        return ChatOut(reply=f"Could not reach that site ({_error_text(exc)}). Check the address and try again.", intent="error")
    except Exception as exc:
        logger.error("chat_scan_failed error_type=%s", type(exc).__name__)
        raise HTTPException(status_code=500, detail="The scan failed unexpectedly. Try again.") from exc

    destination_id = body.next_scan_session_id or body.session_id
    destination = await _session(body.next_scan_session_id) if body.next_scan_session_id else session
    text = destination.format_scan(report)
    await _persist(destination_id, destination)
    return ChatOut(reply=text, report=report.as_dict())
