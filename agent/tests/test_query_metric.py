import asyncio

import pytest
from pydantic import ValidationError

from analyst.catalog import Catalog
from analyst.lake import Lake
from analyst.semantic.request import BadRequest, MetricRequest
from analyst.tools.query_metric import query_metric
from analyst.tools.results import Result

JANUARY = {"start": "2017-01-01", "end": "2017-01-31"}
FEBRUARY = {"start": "2017-02-01", "end": "2017-02-28"}
CHANNEL = "dim_channel.channel"


def ask(catalog: Catalog, lake: Lake, **request: object) -> Result:
    form = MetricRequest.model_validate({"period": JANUARY, **request})
    return asyncio.run(query_metric(form, catalog, lake))


def test_the_last_day_counts(catalog: Catalog, lake: Lake):
    metrics = ["sessions", "users", "orders", "revenue", "conversion_rate", "average_order_value"]
    result = ask(catalog, lake, metrics=metrics)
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


def test_every_metric_in_the_ossie_file_works(catalog: Catalog, lake: Lake):
    for name in catalog.model.metrics:
        assert len(ask(catalog, lake, metrics=[name]).rows) == 1, name


def test_visits_and_products_are_not_mixed(catalog: Catalog, lake: Lake):
    with pytest.raises(BadRequest, match="different tables"):
        _ = ask(catalog, lake, metrics=["sessions", "units_sold"])


def test_a_changed_formula_changes_the_answer(catalog: Catalog, lake: Lake):
    metric = catalog.model.metrics["sessions"]
    expression = metric.expression.model_copy(update={"sql": "SUM(fct_sessions.visits * 10)"})
    changed = metric.model_copy(update={"expression": expression})
    model = catalog.model._replace(metrics={"sessions": changed})
    assert ask(catalog._replace(model=model), lake, metrics=["sessions"]).rows == [{"sessions": 20}]


def test_sorts_and_limits(catalog: Catalog, lake: Lake):
    result = ask(catalog, lake, metrics=["revenue"], dimensions=[CHANNEL], sort_by="revenue", limit=1)
    assert result.rows == [{"channel": "Direct", "revenue": 30.0}]
    assert result.cut_off


def test_accepts_other_spelling_and_suggests_values(catalog: Catalog, lake: Lake):
    organic = [{"field": CHANNEL, "values": ["organic search"]}]
    assert ask(catalog, lake, metrics=["sessions"], filters=organic).rows == [{"sessions": 1}]
    with pytest.raises(BadRequest, match=r"Similar values: \['Organic Search'\]"):
        _ = ask(catalog, lake, metrics=["sessions"], filters=[{"field": CHANNEL, "values": ["organic"]}])


def test_compares_totals_and_days_when_months_differ(catalog: Catalog, lake: Lake):
    result = ask(catalog, lake, metrics=["revenue"], period=FEBRUARY, compare_with=JANUARY)
    assert result.period_days == [28, 31]
    [row] = result.rows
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


def test_a_channel_missing_in_one_period_still_shows(catalog: Catalog, lake: Lake):
    result = ask(
        catalog, lake, metrics=["orders"], period=FEBRUARY, compare_with=JANUARY, dimensions=[CHANNEL],
        sort_by="orders", sort_by_change=True, sort_order="lowest_first",
    )  # fmt: skip
    assert [(row["channel"], row["orders_change"]) for row in result.rows] == [
        ("Direct", -2),
        ("Organic Search", 1),
    ]


def test_the_shown_sql_is_the_sql_that_ran(catalog: Catalog, lake: Lake):
    filters = [{"field": CHANNEL, "values": ["Direct", "Organic Search"]}]
    released = f"AT (VERSION => {catalog.release.gold_version})"
    result = ask(catalog, lake, metrics=["conversion_rate"], filters=filters, compare_with=FEBRUARY)
    assert asyncio.run(lake.query(result.sql)) == result.rows
    assert result.sql.count("gold.ga.fct_sessions") == result.sql.count(f"AS fct_sessions {released}") == 2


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
def test_refuses_what_ossie_does_not_offer(catalog: Catalog, lake: Lake, request_: dict[str, object]):
    with pytest.raises(BadRequest):
        _ = ask(catalog, lake, **request_)


def test_the_form_has_no_place_for_sql():
    with pytest.raises(ValidationError):
        _ = MetricRequest.model_validate({"metrics": ["sessions"], "period": JANUARY, "sql": "DROP TABLE a"})


def test_a_quote_in_a_value_stays_a_value(catalog: Catalog, lake: Lake):
    filters = [{"field": CHANNEL, "values": ["' OR 1 = 1 --"]}]
    with pytest.raises(BadRequest, match="has no value"):
        _ = ask(catalog, lake, metrics=["sessions"], filters=filters)


def test_every_field_has_the_name_of_its_column(catalog: Catalog):
    """The SQL reads gold itself, so a name that exists only in the Ossie file would not be found there."""
    fields = [field for dataset in catalog.model.datasets.values() for field in dataset.fields]
    assert [field.name for field in fields if field.name != field.expression.sql] == []


MONTHS = {"start": "2016-12-01", "end": "2017-02-28"}


def test_month_over_month_comes_from_the_ossie_file(catalog: Catalog, lake: Lake):
    metrics = ["revenue", "revenue_previous_month", "revenue_mom_change", "revenue_mom_pct"]
    result = ask(catalog, lake, metrics=metrics, period=MONTHS)
    assert result.rows == [
        {"month_start": "2017-01-01", "revenue": 30.0, "revenue_previous_month": None, "revenue_mom_change": None, "revenue_mom_pct": None},
        {"month_start": "2017-02-01", "revenue": 99.0, "revenue_previous_month": 30.0, "revenue_mom_change": 69.0, "revenue_mom_pct": 230.0},
    ]  # fmt: skip
    assert "RANGE BETWEEN" in result.sql
    assert result.period_days == [30, 31, 31, 28]
    assert asyncio.run(lake.query(result.sql)) == result.rows


def test_month_over_month_equals_the_comparison_of_two_periods(catalog: Catalog, lake: Lake):
    """Two ways to the same number: the formula of the Ossie file, and our own comparison of any two periods."""
    february = {"metrics": ["revenue", "users", "conversion_rate", "average_order_value"], "period": FEBRUARY}
    [two_periods] = ask(catalog, lake, **february, compare_with=JANUARY).rows
    names = [
        "revenue_mom_change",
        "users_mom_change",
        "conversion_rate_mom_change",
        "average_order_value_mom_pct",
    ]
    [by_month] = ask(catalog, lake, metrics=names, period=FEBRUARY).rows
    assert by_month["revenue_mom_change"] == two_periods["revenue_change"]
    assert by_month["users_mom_change"] == two_periods["users_change"]
    assert by_month["conversion_rate_mom_change_points"] == two_periods["conversion_rate_pct_change"]
    assert by_month["average_order_value_mom_pct"] == two_periods["average_order_value_change_pct"]


def test_month_over_month_looks_back_within_one_channel(catalog: Catalog, lake: Lake):
    rows = ask(catalog, lake, metrics=["sessions_previous_month"], period=FEBRUARY, dimensions=[CHANNEL]).rows
    assert rows == [{"month_start": "2017-02-01", "channel": "Organic Search", "sessions_previous_month": 1}]


@pytest.mark.parametrize(
    "request_",
    [
        {"period": {"start": "2017-01-15", "end": "2017-02-28"}},
        {"period": FEBRUARY, "compare_with": JANUARY},
        {"period": FEBRUARY, "filters": [{"field": "dim_date.month", "values": [2]}]},
    ],
)
def test_month_over_month_needs_whole_months(catalog: Catalog, lake: Lake, request_: dict[str, object]):
    with pytest.raises(BadRequest):
        _ = ask(catalog, lake, metrics=["revenue_mom_change"], **request_)
