"""Which Claude session continues each chat, whose chat it is, and the data and definitions it started on.

The SDK keeps the conversation itself: https://code.claude.com/docs/en/agent-sdk/sessions
"""

import asyncio
import fcntl
import os
from collections import defaultdict
from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import ClassVar, NamedTuple

from claude_agent_sdk import ResultMessage
from pydantic import BaseModel, TypeAdapter

from analyst.reply.insights import session_usage
from app.contract import Answer, Usage

RELOADED = (
    "The data, its definitions or this assistant changed since this chat began, so I started it afresh. "
    + "I no longer know the earlier answers above."
)
FACT_LENGTH = 300
UNTITLED = "Untitled chat"


class NotOwner(Exception):
    pass


class Saved(BaseModel):
    """A chat: its owner, session, the data it began on, the usage so far and the facts its answers rest on.

    The facts travel with each follow-up, so exact figures survive the CLI summarising a long session.
    """

    user: str
    state: str
    session_id: str | None = None
    used: Usage | None = None
    facts: list[str] = []
    title: str = ""
    updated_at: datetime | None = None
    forked_from: str | None = None

    @property
    def shown_title(self) -> str:
        return self.title or UNTITLED

    def prompt(self, question: str, dates: str) -> str:
        """The question with today's dates. The instructions stay fixed, because a chat must not change them."""
        parts = [f"<dates>\n{dates}\n</dates>"]
        if self.facts:
            facts = "\n".join(f"- {fact}" for fact in self.facts)
            parts.append(f"<facts>\nEarlier answers in this chat:\n{facts}\n</facts>")
        return "\n\n".join([*parts, question])

    def answered(
        self,
        result: ResultMessage,
        question: str,
        turn: Answer,
        facts_kept: int,
        title_length: int,
    ) -> "Saved":
        """The chat after this answer: its session, usage so far, title, and the answer as a fact if a query backs it."""
        facts = self.facts
        if turn.tables and not turn.blocked and not turn.withheld:
            facts = [*facts, f"{question} -> {turn.text[:FACT_LENGTH]}"][-facts_kept:]
        return self.model_copy(
            update={
                "session_id": result.session_id,
                "used": session_usage(result),
                "facts": facts,
                "title": self.title or question[:title_length],
                "updated_at": datetime.now(UTC),
            }
        )

    def restarted(self, state: str) -> "Saved":
        """The same chat on new data: its title and owner stay, its session and facts start over."""
        return Saved(
            user=self.user,
            state=state,
            title=self.title,
            forked_from=self.forked_from,
        )

    def forked(self, session_id: str, source_chat_id: str) -> "Saved":
        """A copy that carries on separately in its own session, counting usage from zero."""
        return self.model_copy(
            update={
                "session_id": session_id,
                "used": None,
                "title": f"{self.shown_title} (fork)",
                "updated_at": datetime.now(UTC),
                "forked_from": source_chat_id,
            }
        )


class Lookup(NamedTuple):
    saved: Saved
    note: str | None


class Sessions:
    """The chats' sessions on disk, with one lock per chat so it answers one question at a time."""

    _format: ClassVar[TypeAdapter[dict[str, Saved]]] = TypeAdapter(dict[str, Saved])

    def __init__(self, path: Path):
        self._path: Path = path
        self._locks: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    def lock(self, chat_id: str) -> asyncio.Lock:
        return self._locks[chat_id]

    def all(self) -> dict[str, Saved]:
        try:
            return self._format.validate_json(self._path.read_bytes())
        except (FileNotFoundError, ValueError):
            return {}

    def get(self, chat_id: str) -> Saved | None:
        return self.all().get(chat_id)

    def lookup(self, chat_id: str, user: str, state: str) -> Lookup:
        """The chat to continue; a new one when there is none, or its fresh start when the data changed."""
        saved = self.get(chat_id)
        if saved is None:
            return Lookup(Saved(user=user, state=state), None)
        if saved.user != user:
            raise NotOwner(chat_id)
        if saved.state != state:
            return Lookup(saved.restarted(state), RELOADED)
        return Lookup(saved, None)

    def save(self, chat_id: str, saved: Saved) -> None:
        """Write the chat, re-reading the file under a lock so a chat another process saved meanwhile stays."""
        with self._file_lock():
            chats = self.all() | {chat_id: saved}
            tmp = self._path.with_suffix(".tmp")
            _ = tmp.write_bytes(self._format.dump_json(chats, indent=2))
            os.replace(tmp, self._path)

    @contextmanager
    def _file_lock(self) -> Generator[None]:
        with self._path.with_suffix(".lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)
