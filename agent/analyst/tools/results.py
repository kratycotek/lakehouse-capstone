"""What a tool found: the rows, and everything needed to explain them."""

import hashlib
import json
from collections import OrderedDict

from pydantic import BaseModel

from analyst.rows import Row

KEPT = 500
NOT_GOVERNED = "Not a governed metric, not confirmed"


class Result(BaseModel):
    id: str
    governed: bool
    """True when every formula came from the Ossie file."""
    sql: str
    rows: list[Row]
    cut_off: bool = False
    period: str
    metrics: list[str] = []
    warnings: list[str] = []
    state: str
    """The gold version and Ossie version behind it."""

    @property
    def basis(self) -> str:
        """What an answer from this result rests on, in one line."""
        kind = "Metrics from Ossie" if self.governed else NOT_GOVERNED
        return f"{kind} · {self.period} · {self.state}"

    def for_agent(self) -> str:
        """A first line for the chat's step list, then warnings and rows."""
        cut = ", cut off: there are more" if self.cut_off else ""
        warnings = self.warnings if self.governed else [NOT_GOVERNED, *self.warnings]
        notes = "".join(f"Warning: {warning}\n" for warning in warnings)
        return f"Query {self.id}: {len(self.rows)} rows{cut}, {self.period}\n{notes}{json.dumps(self.rows)}"


class Results:
    """The latest results, in memory only."""

    def __init__(self) -> None:
        self._results: OrderedDict[str, Result] = OrderedDict()

    def add(self, result: Result) -> None:
        self._results[result.id] = result
        self._results.move_to_end(result.id)
        while len(self._results) > KEPT:
            _ = self._results.popitem(last=False)

    def get(self, result_id: str) -> Result | None:
        return self._results.get(result_id)


def result_id(sql: str, state: str) -> str:
    """The same query on the same data and definitions gets the same id."""
    return hashlib.sha256(f"{state}\n{sql}".encode()).hexdigest()[:6]
