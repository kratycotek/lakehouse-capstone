"""Serve the chat page, stream each Answer snapshot to it as server-sent events, and serve past chats."""

import asyncio
import os
import secrets
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Annotated

from fastapi import Cookie, Depends, FastAPI, HTTPException
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from analyst.chat.chats import Chat, ChatSummary, NoSuchChat
from analyst.chat.live import NotRunning, TooLate
from analyst.chat.sessions import NotOwner
from analyst.context import shared
from analyst.guard.question import Refused
from analyst.reply import trace
from analyst.run_agent import run_agent, steer, stop

STATIC = Path(__file__).resolve().parent / "static"
YEAR_S = 365 * 24 * 3600
LIVE_RELOAD = os.environ.get("LIVE_RELOAD") == "1"
RELOAD_SCRIPT = '<script>new EventSource("/dev/reload").onmessage = () => location.reload();</script>'
NO_SUCH_CHAT = HTTPException(404, "No such chat.")
NOT_YOURS = HTTPException(403, "This chat belongs to another user.")
NOTHING_RUNNING = HTTPException(409, "No answer is being worked on in this chat.")

app = FastAPI(title="GA analyst")
app.mount("/static", StaticFiles(directory=STATIC), name="static")


class Question(BaseModel):
    question: str
    chat_id: str


class FollowUp(BaseModel):
    message: str


def visitor(analyst: Annotated[str | None, Cookie()] = None) -> str:
    """Who is asking. The server hands out this ID in a cookie that scripts can't read, so nobody can claim another."""
    if analyst is None:
        raise HTTPException(401, "Open the page first.")
    return analyst


type Visitor = Annotated[str, Depends(visitor)]


@app.get("/", response_class=HTMLResponse)
def page(analyst: Annotated[str | None, Cookie()] = None) -> HTMLResponse:
    html = (STATIC / "index.html").read_text()
    response = HTMLResponse(html.replace("</body>", f"{RELOAD_SCRIPT}\n</body>") if LIVE_RELOAD else html)
    if analyst is None:
        response.set_cookie(
            "analyst", secrets.token_urlsafe(32), max_age=YEAR_S, httponly=True, samesite="strict"
        )
    return response


@app.post("/api/ask")
async def ask(body: Question, user: Visitor) -> StreamingResponse:
    async def events() -> AsyncIterator[str]:
        async for snapshot in run_agent(body.question, body.chat_id, user):
            yield f"data: {snapshot.model_dump_json()}\n\n"
        yield "event: done\ndata: {}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream")


@app.get("/api/chats")
def chats(user: Visitor) -> list[ChatSummary]:
    """The user's past chats, most recent first."""
    return shared().chats.of_user(user)


@app.get("/api/chats/{chat_id}")
def chat(chat_id: str, user: Visitor) -> Chat:
    """One past chat with its turns, to draw it again and carry on."""
    try:
        return shared().chats.open(chat_id, user)
    except NoSuchChat:
        raise NO_SUCH_CHAT from None
    except NotOwner:
        raise NOT_YOURS from None


@app.post("/api/chats/{chat_id}/fork")
async def fork(chat_id: str, user: Visitor) -> ChatSummary:
    """Copy a chat into a new one that carries on separately."""
    try:
        return await shared().chats.fork(chat_id, user)
    except NoSuchChat:
        raise NO_SUCH_CHAT from None
    except NotOwner:
        raise NOT_YOURS from None


@app.post("/api/chats/{chat_id}/follow-up", status_code=202)
async def follow_up(chat_id: str, body: FollowUp, user: Visitor) -> dict[str, str]:
    """Steer the answer being worked on: 409 when it's too late and the message should be asked next,
    422 when the input guard refuses it."""
    try:
        await steer(chat_id, user, body.message)
    except NotRunning:
        raise NOTHING_RUNNING from None
    except TooLate:
        raise HTTPException(409, "The answer is already being written.") from None
    except Refused as refused:
        raise HTTPException(422, str(refused)) from None
    except NotOwner:
        raise NOT_YOURS from None
    return {}


@app.post("/api/chats/{chat_id}/stop", status_code=202)
async def stop_answer(chat_id: str, user: Visitor) -> dict[str, str]:
    """Interrupt the answer being worked on; its stream ends with what it had so far."""
    try:
        await stop(chat_id, user)
    except NotRunning:
        raise NOTHING_RUNNING from None
    except NotOwner:
        raise NOT_YOURS from None
    return {}


@app.get("/traces/{trace_id}", response_class=HTMLResponse)
def trace_page(trace_id: str) -> str:
    """One answer's trace: each model call and tool run, when it started and how long it took."""
    if (html := trace.page(trace_id, shared().settings.data_dir / "traces")) is None:
        raise HTTPException(404, "No such trace.")
    return html


def _last_change() -> float:
    return max(file.stat().st_mtime for file in STATIC.iterdir())


if LIVE_RELOAD:

    @app.get("/dev/reload")
    async def reload_events() -> StreamingResponse:
        """Tell open pages to reload whenever a file in app/static changes."""

        async def events() -> AsyncIterator[str]:
            shown = _last_change()
            while True:
                await asyncio.sleep(0.5)
                if (now := _last_change()) != shown:
                    shown = now
                    yield "data: reload\n\n"

        return StreamingResponse(events(), media_type="text/event-stream")
