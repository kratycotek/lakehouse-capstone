import asyncio

import psycopg
import pytest
from pydantic import ValidationError

from analyst.semantic.catalog import Catalog
from analyst.semantic.request import BadRequest, MetricRequest
from analyst.tools.query_metric import query_metric
from analyst.tools.results import Result
from analyst.warehouse import Warehouse

JANUARY = {"start": "2017-01-01", "end": "2017-01-31"}
FEBRUARY = {"start": "2017-02-01", "end": "2017-02-28"}
CHANNEL = "dim_channel.channel"


def ask(catalog: Catalog, warehouse: Warehouse, **request: object) -> Result:
    form = MetricRequest.model_validate({"period": JANUARY, **request})
    return asyncio.run(query_metric(form, catalog, warehouse))


def test_the_last_day_counts(catalog: Catalog, warehouse: Warehouse):
    metrics = ["sessions", "users", "orders", "revenue", "conversion_rate", "average_order_value"]
    result = ask(catalog, warehouse, metrics=metrics)
    assert result.rows == [
        {
            "sessions": 2,
            "users": 1,
            "orders": 2,
            "revenue": 30.0,
            "conversion_rate_pct": 50.0,  # one of two visits ordered, even though it ordered twice
            "average_order_value": 15.0,
        }
    ]
    assert result.warnings == ["This result: the average or rate rests on only 2 orders"]


def test_every_metric_in_the_ossie_file_works(catalog: Catalog, warehouse: Warehouse):
    for name in catalog.model.metrics:
        assert len(ask(catalog, warehouse, metrics=[name]).rows) == 1, name


def test_visits_and_products_are_not_mixed(catalog: Catalog, warehouse: Warehouse):
    with pytest.raises(BadRequest, match="different tables"):
        _ = ask(catalog, warehouse, metrics=["sessions", "units_sold"])


def test_a_changed_formula_changes_the_answer(catalog: Catalog, warehouse: Warehouse):
    metric = catalog.model.metrics["sessions"]
    expression = metric.expression.model_copy(update={"sql": "SUM(fct_sessions.visits * 10)"})
    changed = metric.model_copy(update={"expression": expression})
    model = catalog.model._replace(metrics={"sessions": changed})
    assert ask(catalog._replace(model=model), warehouse, metrics=["sessions"]).rows == [{"sessions": 20}]


def test_sorts_and_limits(catalog: Catalog, warehouse: Warehouse):
    result = ask(catalog, warehouse, metrics=["revenue"], dimensions=[CHANNEL], sort_by="revenue", limit=1)
    assert result.rows == [{"channel": "Direct", "revenue": 30.0}]
    assert result.cut_off


def test_accepts_other_spelling_and_suggests_values(catalog: Catalog, warehouse: Warehouse):
    organic = [{"field": CHANNEL, "values": ["organic search"]}]
    assert ask(catalog, warehouse, metrics=["sessions"], filters=organic).rows == [{"sessions": 1}]
    with pytest.raises(BadRequest, match=r"Similar values: \['Organic Search'\]"):
        _ = ask(catalog, warehouse, metrics=["sessions"], filters=[{"field": CHANNEL, "values": ["organic"]}])


def test_compares_totals_and_days_when_months_differ(catalog: Catalog, warehouse: Warehouse):
    [row] = ask(catalog, warehouse, metrics=["revenue"], period=FEBRUARY, compare_with=JANUARY).rows
    assert row == {
        "revenue": 99.0,
        "revenue_before": 30.0,
        "revenue_change": 69.0,
        "revenue_change_pct": 230.0,
        "revenue_per_day": 3.54,  # 99 / 28
        "revenue_per_day_before": 0.97,  # 30 / 31
        "revenue_per_day_change": 2.57,
        "revenue_per_day_change_pct": 265.36,
    }


def test_a_channel_missing_in_one_period_still_shows(catalog: Catalog, warehouse: Warehouse):
    result = ask(
        catalog, warehouse, metrics=["orders"], period=FEBRUARY, compare_with=JANUARY, dimensions=[CHANNEL],
        sort_by="orders", sort_by_change=True, sort_order="lowest_first",
    )  # fmt: skip
    assert [(row["channel"], row["orders_change"]) for row in result.rows] == [
        ("Direct", -2),
        ("Organic Search", 1),
    ]


def test_the_shown_sql_gives_the_same_rows(catalog: Catalog, warehouse: Warehouse):
    filters = [{"field": CHANNEL, "values": ["Direct", "Organic Search"]}]
    result = ask(catalog, warehouse, metrics=["conversion_rate"], filters=filters, compare_with=FEBRUARY)
    assert asyncio.run(warehouse.query(result.sql)) == result.rows


@pytest.mark.parametrize(
    "request_",
    [
        {"metrics": ["profit"]},
        {"metrics": ["sessions"], "dimensions": ["dim_channel.nope"]},
        {"metrics": ["sessions"], "dimensions": ["release.ossie_file"]},
        {"metrics": ["sessions"], "dimensions": ["fct_sessions.visitor_id"]},  # hidden in Ossie
        {"metrics": ["sessions"], "sort_by": "revenue"},
        {"metrics": ["sessions"], "filters": [{"field": CHANNEL, "values": ["x'); DROP TABLE a; --"]}]},
        {"metrics": ["sessions"], "period": {"start": "2026-12-01", "end": "2026-12-31"}},
    ],
)
def test_refuses_what_ossie_does_not_offer(
    catalog: Catalog, warehouse: Warehouse, request_: dict[str, object]
):
    with pytest.raises(BadRequest):
        _ = ask(catalog, warehouse, **request_)


def test_the_form_has_no_place_for_sql():
    with pytest.raises(ValidationError):
        _ = MetricRequest.model_validate({"metrics": ["sessions"], "period": JANUARY, "sql": "DROP TABLE a"})


def test_the_login_can_not_write(reader_url: str):
    with psycopg.connect(reader_url) as con, pytest.raises(psycopg.errors.InsufficientPrivilege):
        _ = con.execute("DELETE FROM serving.fct_sessions")
