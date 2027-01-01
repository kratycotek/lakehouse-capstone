"""Every question can use an older version of gold."""

import asyncio
import datetime as dt

import duckdb
import psycopg
import pytest

from analyst.catalog import Catalog
from analyst.lake import Lake, LakeSettings
from analyst.rows import QueryError
from analyst.semantic.request import BadRequest, Filter, MetricRequest, Period
from analyst.tools import explain_change, explain_result, run_readonly_sql
from analyst.tools.list_versions import list_versions
from analyst.tools.query_metric import query_metric
from analyst.tools.results import Result, Results
from tests.conftest import Gold

JANUARY = Period(start=dt.date(2017, 1, 1), end=dt.date(2017, 1, 31))
FEBRUARY = Period(start=dt.date(2017, 2, 1), end=dt.date(2017, 2, 28))


def ask(gold: Gold, catalog: Catalog, **request: object) -> Result:
    form = MetricRequest.model_validate({"metrics": ["revenue"], "period": JANUARY, **request})
    return asyncio.run(query_metric(form, catalog, gold.lake))


def test_a_metric_in_an_older_version(gold: Gold, catalog: Catalog):
    result = ask(gold, catalog, metrics=["revenue", "orders"], as_of=gold.first)
    assert result.rows == [{"revenue": 15.0, "orders": 1}]
    assert any("held 1 days: 2017-01-01 to 2017-01-01" in warning for warning in result.warnings)
    assert any("no record that gold version" in warning for warning in result.warnings)
    assert "no check against BigQuery on record, with today's formulas" in result.basis


def test_two_versions_in_one_query(gold: Gold, catalog: Catalog):
    result = ask(gold, catalog, compare_as_of=gold.first, metrics=["orders"])
    row = result.rows[0]
    assert (row["orders"], row["orders_before"], row["orders_change"]) == (2, 1, 1)
    assert f"AT (VERSION => {gold.released})" in result.sql
    assert result.sql.count("AT (VERSION => ") == 2
    assert asyncio.run(gold.lake.query(result.sql)) == result.rows


def test_two_periods_in_one_older_version(gold: Gold, catalog: Catalog):
    with pytest.raises(BadRequest, match="no data for 2017-02-01 to 2017-02-28 yet: gold version"):
        _ = ask(gold, catalog, period=FEBRUARY, compare_with=JANUARY, as_of=gold.first)


def test_both_versions_get_the_same_filter_however_it_is_spelled(gold: Gold, catalog: Catalog):
    direct = [Filter(field="dim_channel.channel", values=["dIReCT"])]
    result = ask(gold, catalog, compare_as_of=gold.first, filters=direct)
    assert (result.rows[0]["revenue"], result.rows[0]["revenue_before"]) == (30.0, 15.0)
    assert result.sql.count("'Direct'") == 2


def test_free_sql_on_an_older_version(gold: Gold, catalog: Catalog):
    args = run_readonly_sql.Args(
        sql="SELECT max(revenue_usd) AS highest FROM fct_sessions", period=JANUARY, as_of=gold.first
    )
    result = asyncio.run(run_readonly_sql.run_readonly_sql(args, catalog, gold.lake))
    assert (result.rows, result.kind) == ([{"highest": 15.0}], "free SQL")
    assert "gold version" in result.basis


def test_a_change_can_only_be_explained_with_all_its_days(gold: Gold, catalog: Catalog):
    args = explain_change.Args(period=JANUARY, compare_with=FEBRUARY, as_of=gold.first)
    with pytest.raises(BadRequest, match="Not all days"):
        _ = asyncio.run(explain_change.explain_change(args, catalog, gold.lake))


def test_an_old_number_can_be_explained_until_the_next_release(gold: Gold, catalog: Catalog):
    results = Results()
    result = ask(gold, catalog, as_of=gold.first)
    results.add(result)
    text = explain_result.explain_result(explain_result.Args(query=result.id), catalog, results)
    assert "gold version" in text and '"datasets": ["fct_sessions"]' in text
    results.add(result.model_copy(update={"release": "gold 1, model x"}))
    with pytest.raises(BadRequest, match="before the last release"):
        _ = explain_result.explain_result(explain_result.Args(query=result.id), catalog, results)


def test_missing_days_inside_a_version_are_told_and_not_explained(gold: Gold, catalog: Catalog):
    """The test data has visits on 5 of the 120 days."""
    result = ask(gold, catalog)
    assert any(
        warning.startswith("29 days inside 2017-01-01 to 2017-01-31 are missing")
        for warning in result.warnings
    )


def test_a_moment_before_the_oldest_version_is_refused(gold: Gold, catalog: Catalog):
    with pytest.raises(BadRequest, match="no version of the data from before 2020-01-01"):
        _ = ask(gold, catalog, as_of=dt.datetime(2020, 1, 1))


def test_a_field_that_did_not_exist_then_is_refused(gold: Gold, catalog: Catalog):
    with pytest.raises(BadRequest, match="is_bounce"):
        _ = ask(gold, catalog, metrics=["bounce_rate"], as_of=gold.first)


def test_the_versions_are_a_table_with_the_sql_that_found_them(gold: Gold, catalog: Catalog):
    result = asyncio.run(list_versions(catalog, gold.lake))
    newest = result.rows[0]
    assert (newest["released_as"], newest["status"], newest["days"]) == (gold.released, "current", 5)
    assert newest["check"] == "equal to BigQuery"
    assert str(newest["written"]).endswith("+0545")
    assert [row["days"] for row in result.rows[1:3]] == [1, 0]  # one visit, and before that still empty
    found = asyncio.run(gold.lake.query(result.sql))
    assert len(found) == len(result.rows)


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM gold.ga.fct_sessions",
        "CREATE TABLE gold.ga.x AS SELECT 1",
        "SELECT * FROM read_text('/etc/passwd')",
        "COPY (SELECT 1) TO '/tmp/stolen.csv'",
        "ATTACH '/tmp/other.db'",
        "SET enable_external_access = true",
    ],
)
def test_the_connection_can_only_read_gold(lake: Lake, sql: str):
    """Our own code checks every SQL first. If that ever failed, these locks would still hold."""
    with pytest.raises((duckdb.Error, BadRequest, QueryError)):
        _ = asyncio.run(lake.query(sql))


@pytest.mark.usefixtures("gold")
def test_the_login_can_not_change_the_list_of_versions(lake_url: str):
    with psycopg.connect(lake_url) as con, pytest.raises(psycopg.errors.InsufficientPrivilege):
        _ = con.execute("DELETE FROM ducklake_snapshot")


def test_an_error_never_shows_the_password():
    settings = LakeSettings(host="localhost", port=1, password="very secret", storage_password="x")
    with pytest.raises(QueryError) as failure:
        _ = asyncio.run(Lake(settings, "UTC", 50, 10).query("SELECT 1"))
    assert "secret" not in str(failure.value)
    assert failure.value.__cause__ is None


def test_a_version_that_is_gone_says_so(lake: Lake):
    with pytest.raises(QueryError, match="no longer kept"):
        _ = asyncio.run(lake.query("SELECT 1 FROM gold.ga.fct_sessions AS f AT (VERSION => 99999)"))


def test_gold_is_opened_again_after_a_failure(lake: Lake):
    with pytest.raises(QueryError):
        _ = asyncio.run(lake.query("SELECT * FROM read_text('/etc/passwd')"))
    assert asyncio.run(lake.query("SELECT 1 AS one")) == [{"one": 1}]
