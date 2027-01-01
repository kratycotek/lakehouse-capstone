import asyncio
import copy
import datetime as dt

import pytest
from pydantic import TypeAdapter

from analyst.catalog import Catalog
from analyst.guard.sql import check_sql
from analyst.lake import Lake
from analyst.rows import QueryError
from analyst.semantic.compiler import Side
from analyst.semantic.request import BadRequest, Period
from analyst.tools import describe_dataset, explain_result, list_metrics, run_readonly_sql
from analyst.tools.results import Results
from analyst.warehouse import Warehouse

PERIOD = Period(start=dt.date(2016, 11, 1), end=dt.date(2017, 2, 28))


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT count(*) FROM ga.fct_sessions WHERE pageviews > 10",
        "SELECT count(*) FROM fct_sessions",
        "SELECT count(*) FROM gold.ga.fct_sessions",
        "SELECT median(pageviews) FROM fct_sessions",
        "WITH big AS (SELECT * FROM ga.fct_sessions WHERE pageviews > 10) SELECT count(*) FROM big",
        "SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY pageviews) FROM ga.fct_sessions",
        "SELECT channel FROM ga.dim_channel UNION SELECT 'x'",
    ],
)
def test_allows_reading(sql: str, catalog: Catalog, lake: Lake):
    side = Side(PERIOD, catalog.release.gold_version)
    assert asyncio.run(lake.query(check_sql(sql, catalog.model, side).sql))


@pytest.mark.parametrize(
    "sql",
    [
        "DROP TABLE ga.fct_sessions",
        "DELETE FROM ga.fct_sessions",
        "SELECT 1; DELETE FROM ga.fct_sessions",
        "WITH gone AS (DELETE FROM ga.fct_sessions RETURNING *) SELECT * FROM gone",
        "SELECT * INTO copy FROM ga.fct_sessions",
        "SELECT * FROM ga.fct_sessions FOR UPDATE",
        "COPY ga.fct_sessions TO '/tmp/x'",
        "SET statement_timeout = 0",
        "SELECT set_config('statement_timeout', '0', false)",
        "SELECT pg_read_file('/etc/passwd')",
        "SELECT * FROM pg_ls_dir('.')",
        "SELECT query_to_xml('DELETE FROM ga.fct_sessions', true, true, '')",
        "SELECT pg_sleep(100)",
        "SELECT * FROM dblink('host=x', 'SELECT 1') AS t(a int)",
        "SELECT * FROM public.secret",
        "SELECT * FROM secret",
        "SELECT * FROM ga.release",
        "SELECT * FROM serving.release",
        "SELECT * FROM ga.release_log",
        "SELECT * FROM silver.ga.slv_sessions",
        "SELECT * FROM fct_sessions AT (VERSION => 1)",
        "SELECT * FROM read_text('/etc/passwd')",
        "SELECT * FROM '/etc/passwd'",
        "SELECT * FROM read_parquet('s3://silver/**')",
        "SELECT * FROM glob('/*')",
        "SELECT * FROM duckdb_secrets()",
        "SELECT * FROM ducklake_snapshots('gold')",
        "SELECT * FROM __ducklake_metadata_gold.ducklake_snapshot",
        "SELECT getenv('HOME'), channel FROM dim_channel",
        "SELECT getvariable('x'), channel FROM dim_channel",
        "SELECT COLUMNS(c -> c LIKE '%') FROM dim_channel",
        "ATTACH '/tmp/other.db'",
        "INSTALL httpfs",
        "LOAD httpfs",
        "PRAGMA database_list",
        "CALL ducklake_expire_snapshots('gold')",
        "EXPLAIN ANALYZE SELECT * FROM fct_sessions",
        "SELECT * FROM pg_catalog.pg_roles",
        "SELECT * FROM pg_roles",
        "SELECT * FROM information_schema.tables",
        "SELECT (SELECT word FROM public.secret)",
        # the name is valid inside the WITH only, so outside it is the real table
        "WITH a AS (WITH secret AS (SELECT 1 AS word) SELECT * FROM secret) SELECT * FROM a, secret",
        "SELECT count(*) FROM ga.fct_sessions, (WITH secret AS (SELECT 1) SELECT 1) AS x, secret",
        "WITH RECURSIVE n AS (SELECT 1 AS i UNION ALL SELECT i + 1 FROM n) SELECT count(*) FROM n, ga.dim_channel",
        "SELECT version(), channel FROM ga.dim_channel",
        "SELECT current_user, channel FROM ga.dim_channel",
        "SELECT repeat('x', 1000000000) FROM ga.dim_channel",
        "SELECT 1",
        "SELECT * FROM pg_roles, (WITH pg_roles AS (SELECT 1) SELECT * FROM pg_roles) AS x",
        "not sql at all",
        "",
    ],
)
def test_refuses_everything_else(sql: str, catalog: Catalog):
    with pytest.raises(BadRequest):
        _ = check_sql(sql, catalog.model, Side(PERIOD, 1))


def test_a_slow_query_is_stopped(lake: Lake):
    lake = copy.copy(lake)
    lake.timeout_s = 1
    with pytest.raises(QueryError, match="longer than 1 seconds"):
        _ = asyncio.run(
            lake.query(
                "SELECT count(*) FROM range(10000000) a, range(10000000) b WHERE a.range = b.range + 1 OR a.range < 0"
            )
        )


def test_refuses_a_login_that_can_write(admin_url: str):
    with pytest.raises(QueryError, match="more than read"):
        _ = asyncio.run(Warehouse(admin_url, max_rows=50, timeout_s=1).query("SELECT 1"))


def test_the_answer_is_labelled_and_can_be_explained(catalog: Catalog, lake: Lake):
    sql = "SELECT count(*) AS visits FROM ga.fct_sessions WHERE pageviews > 10"
    args = run_readonly_sql.Args(sql=sql, period=PERIOD)
    result = asyncio.run(run_readonly_sql.run_readonly_sql(args, catalog, lake))
    assert result.rows == [{"visits": 2}]
    assert "Not a governed metric, not confirmed" in result.for_agent()

    results = Results()
    results.add(result)
    text = explain_result.explain_result(explain_result.Args(query=result.id), catalog, results)
    explained = TypeAdapter(dict[str, object]).validate_json(text.partition("\n")[2])
    assert explained["kind"] == "free SQL"
    assert (explained["datasets"], explained["filtered_on"]) == (["fct_sessions"], ["10"])
    assert str(explained["state"]).startswith(f"gold {catalog.release.gold_version}, model ")


def visits(sql: str, start: dt.date, end: dt.date, catalog: Catalog, lake: Lake):
    args = run_readonly_sql.Args(sql=sql, period=Period(start=start, end=end))
    return asyncio.run(run_readonly_sql.run_readonly_sql(args, catalog, lake))


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT count(*) AS n FROM ga.fct_sessions",
        "SELECT count(*) AS n FROM fct_sessions AS s WHERE s.pageviews >= 0",
        "WITH v AS (SELECT * FROM fct_sessions) SELECT count(*) AS n FROM v",
        "SELECT (SELECT count(*) FROM fct_sessions) AS n FROM dim_device",
    ],
)
def test_the_period_limits_the_rows_whatever_the_sql_says(sql: str, catalog: Catalog, lake: Lake):
    result = visits(sql, dt.date(2017, 2, 1), dt.date(2017, 2, 28), catalog, lake)
    assert (result.rows, result.period) == ([{"n": 2}], "2017-02-01 to 2017-02-28")  # 5 visits in total


def test_free_sql_outside_the_data_is_refused_or_cut(catalog: Catalog, lake: Lake):
    sql = "SELECT count(*) AS n FROM ga.fct_sessions"
    with pytest.raises(BadRequest, match="does not exist in the data range"):
        _ = visits(sql, dt.date(2026, 12, 1), dt.date(2026, 12, 31), catalog, lake)
    result = visits(sql, dt.date(2017, 2, 1), dt.date(2017, 12, 31), catalog, lake)
    assert result.period == "2017-02-01 to 2017-02-28"
    assert result.warnings


def test_only_the_columns_that_are_used_are_read(catalog: Catalog):
    def read(sql: str) -> str:
        return " ".join(check_sql(sql, catalog.model, Side(PERIOD, 1)).sql.split())

    assert 'SELECT "session_date", "pageviews" FROM gold.ga' in read(
        "SELECT count(*), max(pageviews) FROM fct_sessions WHERE session_date > '2017-01-01'"
    )
    assert '"visitor_id"' in read("SELECT * FROM fct_sessions")


def test_a_column_that_ossie_does_not_name_does_not_exist(catalog: Catalog, lake: Lake):
    with pytest.raises(BadRequest, match="landing_page_key"):
        _ = visits("SELECT max(landing_page_key) FROM fct_sessions", PERIOD.start, PERIOD.end, catalog, lake)


def test_names_and_meanings_come_from_ossie(catalog: Catalog, lake: Lake):
    assert "SUM(fct_sessions.revenue_usd)" in list_metrics.list_metrics(catalog)
    args = describe_dataset.Args(dataset="dim_channel")
    text = asyncio.run(describe_dataset.describe_dataset(args, catalog, lake))
    assert "Organic Search" in text
    assert "Also called: traffic source, acquisition" in text
    assert "channel_key" not in text  # hidden in Ossie
