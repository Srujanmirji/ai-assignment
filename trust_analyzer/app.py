"""FastAPI app: scanner API, chat API and the React dashboard."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .narrator import ChatSession, extract_url
from .safety import UnsafeUrl
from .scanner import scan

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"
DIST = STATIC / "dist"

(DIST / "assets").mkdir(parents=True, exist_ok=True)

app = FastAPI(title="AI Website Trust Analyzer", version="2.0.0")
app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")
app.mount("/static", StaticFiles(directory=STATIC), name="static")

logger = logging.getLogger(__name__)

MAX_SESSIONS = 500
sessions: dict[str, ChatSession] = {}
_sessions_lock = asyncio.Lock()


async def _session(session_id: str) -> ChatSession:
    async with _sessions_lock:
        if session_id not in sessions and len(sessions) >= MAX_SESSIONS:
            del sessions[next(iter(sessions))]  # dicts keep insertion order: drop the oldest only
        return sessions.setdefault(session_id, ChatSession())


class ChatIn(BaseModel):
    session_id: str = Field(default="default", max_length=64)
    message: str = Field(max_length=2048)


class ChatOut(BaseModel):
    reply: str
    intent: str = "chat"
    report: dict | None = None


class ScanIn(BaseModel):
    url: str = Field(max_length=2048)
    session_id: str = Field(default="default", max_length=64)


def _error_text(exc: Exception) -> str:
    return f"{exc}" if str(exc) else exc.__class__.__name__


@app.get("/")
async def index() -> FileResponse:
    for candidate in (DIST / "index.html", STATIC / "index.html"):
        if candidate.exists():
            return FileResponse(candidate)
    raise HTTPException(status_code=500, detail="No frontend build found")


@app.get("/api/health")
async def health() -> JSONResponse:
    return JSONResponse({"status": "ok", "version": app.version, "frontend": (DIST / "index.html").exists()})


@app.post("/api/scan")
async def scan_endpoint(body: ScanIn) -> JSONResponse:
    try:
        report = await scan(body.url)
    except UnsafeUrl as exc:
        return JSONResponse({"error": _error_text(exc), "kind": "blocked"}, status_code=400)
    except (httpx.HTTPError, OSError) as exc:
        return JSONResponse({"error": f"Network failure: {_error_text(exc)}", "kind": "network"}, status_code=502)
    except Exception:
        logger.exception("Unexpected failure scanning %r", body.url)
        return JSONResponse({"error": "The scan failed unexpectedly. Try again.", "kind": "internal"}, status_code=500)
    # A dashboard scan becomes the chat session's context, so follow-up questions
    # answer from the report the user is looking at instead of asking for a URL.
    (await _session(body.session_id)).report = report
    return JSONResponse(report.as_dict())


@app.post("/api/chat", response_model=ChatOut)
async def chat(body: ChatIn) -> ChatOut:
    session = await _session(body.session_id)

    reply = session.handle(body.message)
    if reply is not None:
        return ChatOut(reply=reply.text, intent=reply.intent)

    try:
        report = await scan(extract_url(body.message) or body.message)
    except UnsafeUrl as exc:
        return ChatOut(reply=f"{_error_text(exc)}. Send a public domain like `example.com`.", intent="blocked")
    except (httpx.HTTPError, OSError) as exc:
        return ChatOut(reply=f"Could not reach that site ({_error_text(exc)}). Check the address and try again.", intent="error")
    except Exception as exc:
        logger.exception("Unexpected failure scanning from chat message %r", body.message)
        raise HTTPException(status_code=500, detail="The scan failed unexpectedly. Try again.") from exc

    return ChatOut(reply=session.format_scan(report), report=report.as_dict())
