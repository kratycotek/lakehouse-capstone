"""The decision log: every question, tool call and hand-off as one JSON line."""

import json
import time
import uuid
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from analyst.json_values import Json

_question: ContextVar[str] = ContextVar("question", default="")


@dataclass
class ToolCall:
    error: str = ""
    sql: str = ""
    rows: int | None = None


class DecisionLog:
    def __init__(self, path: Path):
        self._path: Path = path

    def record(self, kind: str, decision: str, subject: Json, **extra: Json) -> None:
        at = datetime.now(UTC).isoformat(timespec="seconds")
        entry = {
            "at": at,
            "question_id": _question.get(),
            "kind": kind,
            "decision": decision,
            "subject": subject,
            **extra,
        }
        with self._path.open("a") as log:
            _ = log.write(json.dumps(entry) + "\n")

    def new_question(self) -> None:
        """Give everything logged from here on, in this task, the same id."""
        _ = _question.set(uuid.uuid4().hex[:12])

    @contextmanager
    def timed(self, tool: str, arguments: Json) -> Generator[ToolCall]:
        call, started = ToolCall(), time.monotonic()
        try:
            yield call
        finally:
            decision = f"refused: {call.error}" if call.error else "ran"
            took = round(time.monotonic() - started, 3)
            self.record(tool, decision, arguments, sql=call.sql, rows=call.rows, seconds=took)
