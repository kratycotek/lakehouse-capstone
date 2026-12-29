"""The decision log: every question, tool call and hand-off as one JSON line."""

import json
import time
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path


@dataclass
class ToolCall:
    error: str = ""
    sql: str = ""
    rows: int | None = None


class DecisionLog:
    def __init__(self, path: Path):
        self._path: Path = path

    def record(self, kind: str, decision: str, subject: object, **extra: object) -> None:
        at = datetime.now(UTC).isoformat(timespec="seconds")
        entry = {"at": at, "kind": kind, "decision": decision, "subject": subject, **extra}
        with self._path.open("a") as log:
            _ = log.write(json.dumps(entry, default=str) + "\n")

    @contextmanager
    def timed(self, tool: str, arguments: object) -> Generator[ToolCall]:
        call, started = ToolCall(), time.monotonic()
        try:
            yield call
        finally:
            decision = f"refused: {call.error}" if call.error else "ran"
            took = round(time.monotonic() - started, 3)
            self.record(tool, decision, arguments, sql=call.sql, rows=call.rows, seconds=took)
