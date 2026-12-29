import asyncio

import pytest
from pydantic import TypeAdapter

from analyst.guard.sql import check_sql
from analyst.semantic.catalog import Catalog
from analyst.semantic.request import BadRequest
from analyst.tools import describe_dataset, explain_result, list_metrics, run_readonly_sql
from analyst.tools.results import Results
from analyst.warehouse import QueryError, Warehouse

TABLES = {"fct_sessions", "dim_channel"}
PERIOD = {"start": "2016-11-01", "end": "2017-02-28"}


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT count(*) FROM serving.fct_sessions WHERE pageviews > 10",
        "SELECT count(*) FROM fct_sessions",
        "WITH big AS (SELECT * FROM serving.fct_sessions WHERE pageviews > 10) SELECT count(*) FROM big",
        "SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY pageviews) FROM serving.fct_sessions",
        "SELECT channel FROM serving.dim_channel UNION SELECT 'x'",
    ],
)
def test_allows_reading(sql: str, warehouse: Warehouse):
    assert asyncio.run(warehouse.query(check_sql(sql, TABLES)))


@pytest.mark.parametrize(
    "sql",
    [
        "DROP TABLE serving.fct_sessions",
        "DELETE FROM serving.fct_sessions",
        "SELECT 1; DELETE FROM serving.fct_sessions",
        "WITH gone AS (DELETE FROM serving.fct_sessions RETURNING *) SELECT * FROM gone",
        "SELECT * INTO copy FROM serving.fct_sessions",
        "SELECT * FROM serving.fct_sessions FOR UPDATE",
        "COPY serving.fct_sessions TO '/tmp/x'",
        "SET statement_timeout = 0",
        "SELECT set_config('statement_timeout', '0', false)",
        "SELECT pg_read_file('/etc/passwd')",
        "SELECT * FROM pg_ls_dir('.')",
        "SELECT query_to_xml('DELETE FROM serving.fct_sessions', true, true, '')",
        "SELECT pg_sleep(100)",
        "SELECT * FROM dblink('host=x', 'SELECT 1') AS t(a int)",
        "SELECT * FROM public.secret",
        "SELECT * FROM secret",
        "SELECT * FROM serving.release",
        "SELECT * FROM pg_catalog.pg_roles",
        "SELECT * FROM pg_roles",
        "SELECT * FROM information_schema.tables",
        "SELECT (SELECT word FROM public.secret)",
        "SELECT * FROM pg_roles, (WITH pg_roles AS (SELECT 1) SELECT * FROM pg_roles) AS x",
        "not sql at all",
        "",
    ],
)
def test_refuses_everything_else(sql: str):
    with pytest.raises(BadRequest):
        _ = check_sql(sql, TABLES)


def test_a_slow_query_is_stopped(warehouse: Warehouse):
    with pytest.raises(QueryError, match="longer than 1 seconds"):
        _ = asyncio.run(warehouse.query("SELECT pg_sleep(5)"))


def test_refuses_a_login_that_can_write(admin_url: str):
    with pytest.raises(QueryError, match="more than read"):
        _ = asyncio.run(Warehouse(admin_url, max_rows=50, timeout_s=1).query("SELECT 1"))


def test_the_answer_is_labelled_and_can_be_explained(catalog: Catalog, warehouse: Warehouse):
    sql = "SELECT count(*) AS visits FROM serving.fct_sessions WHERE pageviews > 10"
    args = run_readonly_sql.Args.model_validate({"sql": sql, "period": PERIOD})
    result = asyncio.run(run_readonly_sql.run_readonly_sql(args, catalog, warehouse))
    assert result.rows == [{"visits": 2}]
    assert "Not a governed metric, not confirmed" in result.for_agent()

    results = Results()
    results.add(result)
    text = explain_result.explain_result(explain_result.Args(query=result.id), catalog, results)
    explained = TypeAdapter(dict[str, object]).validate_json(text.partition("\n")[2])
    assert explained["governed"] is False
    assert str(explained["state"]).startswith("gold 7, model ")


def test_names_and_meanings_come_from_ossie(catalog: Catalog, warehouse: Warehouse):
    assert "SUM(fct_sessions.revenue_usd)" in list_metrics.list_metrics(catalog)
    args = describe_dataset.Args(dataset="dim_channel")
    text = asyncio.run(describe_dataset.describe_dataset(args, catalog, warehouse))
    assert "Organic Search" in text
    assert "channel_key" not in text  # hidden in Ossie
