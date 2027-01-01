"""explain_change: split a change in revenue into its parts. It says what changed, not why."""

import datetime as dt
import math
from typing import NamedTuple

from pydantic import Field

from analyst.catalog import Catalog
from analyst.lake import Lake
from analyst.rows import Row
from analyst.semantic.request import AS_OF, BadRequest, Filter, Form, MetricRequest, Period
from analyst.tools.query_metric import ORDERS, few, query_metric
from analyst.tools.results import Result
from analyst.tools.source import find_source

DESCRIPTION = (
    "Split a change in revenue between two periods into days, visits per day, orders per visit and "
    "revenue per order. Use it for questions such as 'why did revenue drop?'."
)
METRICS = ["sessions", "orders", "revenue"]
NOTE = (
    "The SQL gives the totals of both periods. Our code then splits the change in revenue into these parts."
)


class Args(Form):
    period: Period
    compare_with: Period = Field(description="The earlier period")
    as_of: dt.datetime | None = Field(default=None, description=AS_OF)
    filters: list[Filter] = Field(default=[])


class Driver(NamedTuple):
    name: str
    now: float
    before: float


async def explain_change(args: Args, catalog: Catalog, lake: Lake) -> Result:
    request = MetricRequest(
        metrics=METRICS,
        period=args.period,
        compare_with=args.compare_with,
        as_of=args.as_of,
        filters=args.filters,
    )
    for period in (args.period, args.compare_with):
        source = await find_source(period, args.as_of, catalog, lake)
        if source.cut:
            raise BadRequest(f"Not all days of {period} have data. Choose periods inside the data")
    result = await query_metric(request, catalog, lake)
    [row] = result.rows
    now = _drivers(row, "", args.period.days)
    before = _drivers(row, "_before", args.compare_with.days)
    drivers = [Driver(name, now[name], before[name]) for name in now]
    if any(driver.now <= 0 or driver.before <= 0 for driver in drivers):
        raise BadRequest("One of the periods has no orders or revenue, so its change can't be split")
    return result.model_copy(
        update={
            "id": f"{result.id}x",
            "rows": split_change(drivers),
            "note": NOTE,
            "warnings": [*result.warnings, *few([row], [ORDERS])],
        }
    )


def split_change(drivers: list[Driver]) -> list[Row]:
    """Give each driver its share of the change in the product of all drivers.

    Growth adds up on a logarithmic scale, so the shares add up to the whole change, in any order.
    """
    total_now = math.prod(driver.now for driver in drivers)
    total_before = math.prod(driver.before for driver in drivers)
    change = total_now - total_before
    growth = math.log(total_now / total_before)
    scale = change / growth if growth else total_now
    effects = [round(scale * math.log(driver.now / driver.before), 2) for driver in drivers]
    effects[-1] = round(change - sum(effects[:-1]), 2)  # rounding must not lose a cent
    rows: list[Row] = [
        {"driver": d.name, "before": round(d.before, 4), "now": round(d.now, 4), "effect_usd": effect}
        for d, effect in zip(drivers, effects, strict=True)
    ]
    total: Row = {
        "driver": "revenue",
        "before": round(total_before, 2),
        "now": round(total_now, 2),
        "effect_usd": round(change, 2),
    }
    return [*rows, total]


def _drivers(row: Row, suffix: str, days: int) -> dict[str, float]:
    """Revenue = days x visits per day x orders per visit x revenue per order."""
    visits, orders, revenue = (float(row[f"{name}{suffix}"] or 0) for name in METRICS)
    return {
        "days": days,
        "visits per day": visits / days,
        "orders per visit": orders / visits if visits else 0,
        "revenue per order": revenue / orders if orders else 0,
    }
