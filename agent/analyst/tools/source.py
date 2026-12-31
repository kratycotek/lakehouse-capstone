"""Which version of gold a query reads, and what a reader must know about it."""

import datetime as dt
from typing import NamedTuple

from analyst.catalog import Catalog
from analyst.lake import Lake
from analyst.semantic.compiler import Side
from analyst.semantic.periods import ONLY_LOADED, within
from analyst.semantic.request import BadRequest, Period

SHOWN = 5


class Source(NamedTuple):
    side: Side
    label: str
    cut: bool
    """Whether this version doesn't have all the days that were asked for."""
    warnings: list[str]


async def find_source(asked: Period, as_of: dt.datetime | None, catalog: Catalog, lake: Lake) -> Source:
    """The version that `publish` checked last, or with `as_of` the one that was there at that moment."""
    if as_of is None:
        number, label = catalog.release.gold_version, catalog.state
        warnings: list[str] = []
        held = await lake.held(number, catalog.model)
        period = within(asked, catalog.loaded)
        if period != asked:
            warnings.append(ONLY_LOADED)
    else:
        version = await lake.version_at(as_of, catalog.model, catalog.release.gold_version)
        number = version.number
        label = f"{version.label(lake.zone)}, with today's formulas (model {catalog.model.version})"
        held = await lake.held(number, catalog.model)
        try:
            period = within(asked, held.period)
        except BadRequest:
            raise BadRequest(
                f"There was no data for {asked} yet: {version.label(lake.zone)} held only {held.period}"
            ) from None
        warnings = [f"Gold version {number} held {len(held.days)} days: {held.period}"]
        if period != asked:
            warnings.append(f"So its numbers cover only {period}")
        if not version.released_as:
            warnings.append(f"There is no record that gold version {number} was checked against BigQuery")
    if missing := held.missing(period):
        days = ", ".join(map(str, missing[:SHOWN])) + (", and more" if len(missing) > SHOWN else "")
        warnings.append(f"{len(missing)} days inside {period} are missing in gold version {number}: {days}")
    return Source(Side(period, number), label, bool(missing) or period != asked, warnings)
