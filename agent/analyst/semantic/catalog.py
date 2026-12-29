"""What `publish` released last: the data's dates, and the Ossie file that was checked against it."""

import datetime as dt
from typing import NamedTuple, Protocol

from pydantic import BaseModel

from analyst.rows import Row
from analyst.semantic.compiler import SCHEMA
from analyst.semantic.model import SemanticModel, read_model
from analyst.semantic.periods import relative_periods
from analyst.semantic.request import Period


class Database(Protocol):
    max_rows: int

    async def query(self, sql: str, values: list[object] | None = None) -> list[Row]: ...


class Release(BaseModel):
    """The one row of serving.release."""

    gold_version: int
    published_at: dt.datetime
    ossie_file: str


class Catalog(NamedTuple):
    model: SemanticModel
    release: Release
    loaded: Period

    @property
    def state(self) -> str:
        """Changes when an answer could change: new data or new definitions."""
        return f"gold {self.release.gold_version}, model {self.model.version}"

    def menu(self) -> str:
        """The metrics and fields to choose from, for the agent's instructions."""
        lines = ["Metrics:"]
        for metric in self.model.metrics.values():
            also = (
                f" Also called: {', '.join(metric.ai_context.synonyms)}."
                if metric.ai_context.synonyms
                else ""
            )
            lines.append(f"- {metric.name}: {metric.description}{also}")
        lines.append("Fields to split or filter by:")
        for dataset in self.model.datasets.values():
            lines.append(f"- {dataset.name} ({dataset.description}): {', '.join(dataset.visible_fields)}")
        return "\n".join(lines)

    def dates(self, today: dt.date) -> str:
        """Today's date, and which dates "last month" and the like stand for."""
        lines = [f"Today is {today}, but the data covers only {self.loaded}. So use:"]
        lines += [f"- {name}: {period}" for name, period in relative_periods(self.loaded).items()]
        return "\n".join(lines)


async def read_catalog(database: Database) -> Catalog:
    [row] = await database.query(f"SELECT gold_version, published_at, ossie_file FROM {SCHEMA}.release")
    release = Release.model_validate(row)
    model = read_model(release.ossie_file)
    link = model.calendar_link
    day = f'"{link.from_columns[0]}"'
    [days] = await database.query(
        f'SELECT min({day}) AS "start", max({day}) AS "end" FROM {SCHEMA}.{link.source}'
    )
    return Catalog(model, release, Period.model_validate(days))
