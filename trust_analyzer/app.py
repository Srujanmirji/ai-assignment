"""FastAPI app: scanner API, chat API and the React dashboard."""

from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .narrator import ChatSession
from .scanner import scan
from .safety import UnsafeUrl

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"
DIST = STATIC / "dist"

(DIST / "assets").mkdir(parents=True, exist_ok=True)

app = FastAPI(title="AI Website Trust Analyzer", version="2.0.0")
app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")
app.mount("/static", StaticFiles(directory=STATIC), name="static")

sessions: dict[str, ChatSession] = {}
_sessions_lock = asyncio.Lock()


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
    # A dashboard scan becomes the chat session's context, so follow-up questions
    # answer from the report the user is looking at instead of asking for a URL.
    async with _sessions_lock:
        if len(sessions) >= 500:
            sessions.clear()
        sessions.setdefault(body.session_id, ChatSession()).report = report
    return JSONResponse(report.as_dict())


@app.post("/api/chat", response_model=ChatOut)
async def chat(body: ChatIn) -> ChatOut:
    async with _sessions_lock:
        session = sessions.setdefault(body.session_id, ChatSession())

    reply = session.handle(body.message)
    if reply is not None:
        return ChatOut(reply=reply.text, intent=reply.intent)

    try:
        report = await scan(body.message)
    except UnsafeUrl as exc:
        return ChatOut(reply=f"{_error_text(exc)}. Send a public domain like `example.com`.", intent="blocked")
    except (httpx.HTTPError, OSError) as exc:
        return ChatOut(reply=f"Could not reach that site ({_error_text(exc)}). Check the address and try again.", intent="error")
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=_error_text(exc)) from exc

    return ChatOut(reply=session.format_scan(report), report=report.as_dict())
