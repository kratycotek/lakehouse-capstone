"""The form the agent fills in to ask for a metric. It holds names and values, never SQL."""

import datetime as dt
from typing import ClassVar, Literal, override

from pydantic import BaseModel, ConfigDict, Field, model_validator

type Value = str | int | float | bool
AS_OF = (
    "Use the data as it was stored at this moment, such as 2026-12-28T15:30. "
    + "Leave out for the current data. Not a date of visits"
)


class BadRequest(Exception):
    """The request doesn't fit the Ossie file or the data. The text tells the agent what to change."""


class Form(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")


class Period(Form):
    start: dt.date
    end: dt.date = Field(description="Last day, included")

    @model_validator(mode="after")
    def _in_order(self) -> "Period":
        if self.end < self.start:
            raise ValueError("end is before start")
        return self

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1

    @override
    def __str__(self) -> str:
        return f"{self.start} to {self.end}"


class Filter(Form):
    field: str = Field(description="dataset.field, such as dim_channel.channel")
    operator: Literal["is", "is_not", "at_least", "at_most"] = "is"
    values: list[Value] = Field(min_length=1, description="One value, or several for is and is_not")


class MetricRequest(Form):
    metrics: list[str] = Field(min_length=1, description="Metric names")
    period: Period
    compare_with: Period | None = Field(
        default=None,
        description="Another period, usually earlier: adds each metric's value there and the change",
    )
    as_of: dt.datetime | None = Field(default=None, description=AS_OF)
    compare_as_of: dt.datetime | None = Field(
        default=None,
        description="Another moment, usually earlier: adds each metric's value in the data of that moment and the change. "
        + "The days stay the same, unless compare_with is given too",
    )
    dimensions: list[str] = Field(default=[], description="Split by these, as dataset.field")
    filters: list[Filter] = []
    sort_by: str | None = Field(
        default=None, description="One of the metrics; leave out to sort by dimension"
    )
    sort_by_change: bool = Field(default=False, description="When comparing: sort by the change instead")
    sort_order: Literal["highest_first", "lowest_first"] = "highest_first"
    limit: int = Field(default=50, ge=1, le=50)
