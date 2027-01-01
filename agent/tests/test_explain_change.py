import asyncio

import pytest

from analyst.catalog import Catalog
from analyst.lake import Lake
from analyst.semantic.request import BadRequest
from analyst.tools.explain_change import Args, Driver, explain_change, split_change

JANUARY = {"start": "2017-01-01", "end": "2017-01-31"}
FEBRUARY = {"start": "2017-02-01", "end": "2017-02-28"}


def explain(catalog: Catalog, lake: Lake, **args: object):
    return asyncio.run(explain_change(Args.model_validate(args), catalog, lake))


def test_the_parts_add_up_to_the_change(catalog: Catalog, lake: Lake):
    result = explain(catalog, lake, period=FEBRUARY, compare_with=JANUARY)
    *parts, total = result.rows
    assert "Our code then splits" in result.note
    assert result.warnings == ["This result: the average or rate rests on only 1 order"]
    effects = {str(part["driver"]): float(part["effect_usd"] or 0) for part in parts}
    assert (total["before"], total["now"], total["effect_usd"]) == (30.0, 99.0, 69.0)
    assert round(sum(effects.values()), 2) == 69.0
    assert effects["days"] < 0  # February is shorter
    assert effects["orders per visit"] < 0 < effects["revenue per order"]


def test_only_the_driver_that_moved_gets_the_change():
    rows = split_change([Driver("visits", 200, 100), Driver("revenue per order", 5, 5)])
    assert [row["effect_usd"] for row in rows] == [500.0, 0.0, 500.0]


def test_no_change_has_no_effect():
    assert [row["effect_usd"] for row in split_change([Driver("visits", 3, 3), Driver("price", 2, 2)])] == [
        0,
        0,
        0,
    ]


def test_refuses_a_period_without_orders(catalog: Catalog, lake: Lake):
    november = {"start": "2016-11-01", "end": "2016-11-30"}
    with pytest.raises(BadRequest, match="no orders"):
        _ = explain(catalog, lake, period=FEBRUARY, compare_with=november)
