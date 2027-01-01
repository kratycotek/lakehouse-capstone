"""run_readonly_sql: the way out when no metric fits. Its answers are labelled as not governed."""

import datetime as dt

import sqlglot
from pydantic import Field
from sqlglot import exp

from analyst.catalog import Catalog
from analyst.guard.sql import check_sql
from analyst.lake import Lake
from analyst.semantic.request import AS_OF, Form, Period
from analyst.tools.results import Result, result_id
from analyst.tools.source import find_source

DESCRIPTION = (
    "Run your own DuckDB SELECT on the datasets, only when query_metric can't answer the question. Never calculate an existing "
    "metric with it. Write only the dataset's name after FROM: the version and the period are filled in for you."
)


class Args(Form):
    sql: str
    period: Period = Field(description="The days to read; the SQL sees no other rows")
    as_of: dt.datetime | None = Field(default=None, description=AS_OF)


async def run_readonly_sql(args: Args, catalog: Catalog, lake: Lake) -> Result:
    source = await find_source(args.period, args.as_of, catalog, lake)
    checked = check_sql(args.sql, catalog.model, source.side)
    compared = [
        value.name
        for test in sqlglot.parse_one(args.sql, dialect="duckdb").find_all(exp.Predicate)
        for value in test.find_all(exp.Literal)
    ]
    rows = await lake.query(checked.sql)
    return Result(
        id=result_id(checked.sql, source.label),
        kind="free SQL",
        sql=checked.sql,
        rows=rows[: lake.max_rows],
        cut_off=len(rows) > lake.max_rows,
        period=str(source.side.period),
        warnings=source.warnings,
        filtered_on=compared,
        datasets=checked.datasets,
        state=source.label,
        release=catalog.state,
    )
