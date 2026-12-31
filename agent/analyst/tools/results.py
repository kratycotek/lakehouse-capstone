"""What a tool found: the rows, and everything needed to explain them."""

import hashlib
import json
from collections import OrderedDict
from typing import Literal

from pydantic import BaseModel

from analyst.rows import Row

KEPT = 50
CHATS_KEPT = 100
NOT_GOVERNED = "Not a governed metric, not confirmed"
type Kind = Literal["metrics", "free SQL", "versions"]
KINDS: dict[Kind, str] = {
    "metrics": "Metrics from Ossie",
    "free SQL": NOT_GOVERNED,
    "versions": "Versions of gold",
}


class Result(BaseModel):
    id: str
    kind: Kind
    """With "metrics", every formula came from the Ossie file."""
    sql: str
    rows: list[Row]
    cut_off: bool = False
    period: str
    metrics: list[str] = []
    note: str = ""
    """What our code calculated from the rows of the SQL, if it did."""
    warnings: list[str] = []
    period_days: list[int] = []
    """How long each period is, for "February had 28 days against 31"."""
    filtered_on: list[str] = []
    """The values it filters on, such as 10 for "more than 10 pageviews", or a product name."""
    datasets: list[str] = []
    """The tables it reads."""
    state: str
    """The gold version and Ossie version behind it, as people read it."""
    release: str
    """The release it was made on. After the next one, it can't be explained any more."""

    @property
    def basis(self) -> str:
        """What an answer from this result rests on, in one line."""
        return f"{KINDS[self.kind]} · {self.period} · {self.state}"

    def for_agent(self) -> str:
        """A first line for the chat's step list, then warnings and rows."""
        cut = ", cut off: there are more" if self.cut_off else ""
        warnings = [NOT_GOVERNED, *self.warnings] if self.kind == "free SQL" else self.warnings
        notes = "".join(f"Warning: {warning}\n" for warning in warnings)
        notes += f"{self.note}\n" if self.note else ""
        return f"Query {self.id}: {len(self.rows)} rows{cut}, {self.period}\n{notes}{json.dumps(self.rows)}"


class Results:
    """The latest results of one chat, in memory only."""

    def __init__(self) -> None:
        self._results: OrderedDict[str, Result] = OrderedDict()

    def add(self, result: Result) -> None:
        self._results[result.id] = result
        self._results.move_to_end(result.id)
        while len(self._results) > KEPT:
            _ = self._results.popitem(last=False)

    def get(self, result_id: str) -> Result | None:
        return self._results.get(result_id)


class ResultsByChat:
    """No chat can refer to a result of another one."""

    def __init__(self) -> None:
        self._chats: OrderedDict[str, Results] = OrderedDict()

    def of(self, chat_id: str) -> Results:
        results = self._chats.setdefault(chat_id, Results())
        self._chats.move_to_end(chat_id)
        while len(self._chats) > CHATS_KEPT:
            _ = self._chats.popitem(last=False)
        return results


def result_id(sql: str, state: str) -> str:
    """The same query on the same data and definitions gets the same id."""
    return hashlib.sha256(f"{state}\n{sql}".encode()).hexdigest()[:12]
