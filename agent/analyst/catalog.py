"""What `publish` released last: the data's dates, and the Ossie file that was checked against it."""

import datetime as dt
from typing import NamedTuple

from pydantic import BaseModel

from analyst.lake import Lake
from analyst.semantic.model import Metric, SemanticModel, read_model
from analyst.semantic.periods import relative_periods
from analyst.semantic.request import Period
from analyst.warehouse import Warehouse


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
        lines: list[str] = []
        for table in dict.fromkeys(name for metric in self.model.metrics.values() for name in metric.tables):
            lines.append(f"Metrics from {table}. One query takes metrics from one table only:")
            metrics = [metric for metric in self.model.metrics.values() if table in metric.tables]
            lines += [_described(metric) for metric in metrics if not metric.month]
            if month_over_month := [metric.name for metric in metrics if metric.month]:
                lines.append(f"- Month over month, for whole months only: {', '.join(month_over_month)}")
        lines.append("Fields to split or filter by:")
        for dataset in self.model.datasets.values():
            lines.append(f"- {dataset.name} ({dataset.description}): {', '.join(dataset.visible_fields)}")
        return "\n".join(lines)

    def dates(self, now: dt.datetime) -> str:
        """Today's date, and which dates "last month" and the like stand for."""
        lines = [f"Now it is {now:%Y-%m-%d %H:%M %Z}, but the data covers only {self.loaded}. So use:"]
        lines += [f"- {name}: {period}" for name, period in relative_periods(self.loaded).items()]
        return "\n".join(lines)


def _described(metric: Metric) -> str:
    names = metric.ai_context.synonyms
    return f"- {metric.name}: {metric.description}" + (f" Also called: {', '.join(names)}." if names else "")


async def read_catalog(warehouse: Warehouse, lake: Lake) -> Catalog:
    """What to answer from: the version of gold that Power BI shows too, and the Ossie file it was checked with."""
    [row] = await warehouse.query("SELECT gold_version, published_at, ossie_file FROM release")
    release = Release.model_validate(row)
    model = read_model(release.ossie_file)
    held = await lake.held(release.gold_version, model)
    return Catalog(model, release, held.period)
