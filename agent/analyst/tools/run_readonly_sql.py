"""run_readonly_sql: the way out when no metric fits. Its answers are labelled as not governed."""

from pydantic import Field

from analyst.guard.sql import check_sql
from analyst.semantic.catalog import Catalog, Database
from analyst.semantic.request import Form, Period
from analyst.tools.results import Result, result_id

DESCRIPTION = (
    "Run your own PostgreSQL SELECT on the datasets, only when query_metric can't answer the question. "
    "Never calculate an existing metric with it."
)


class Args(Form):
    sql: str
    period: Period = Field(description="The days the SQL covers")


async def run_readonly_sql(args: Args, catalog: Catalog, database: Database) -> Result:
    sql = check_sql(args.sql, set(catalog.model.datasets))
    rows = await database.query(sql)
    return Result(
        id=result_id(sql, catalog.state),
        governed=False,
        sql=sql,
        rows=rows[: database.max_rows],
        cut_off=len(rows) > database.max_rows,
        period=str(args.period),
        state=catalog.state,
    )
