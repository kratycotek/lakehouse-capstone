"""Check the free SQL of run_readonly_sql by parsing it. The read-only login is the second lock."""

from typing import NamedTuple

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError
from sqlglot.optimizer.scope import traverse_scope

from analyst.semantic.compiler import Side, literal
from analyst.semantic.model import GOLD, Dataset, SemanticModel
from analyst.semantic.request import BadRequest

NOT_READING = (exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.Into, exp.Lock)
# Everything else is refused, also functions that would be harmless. A list of dangerous ones is never complete.
ALLOWED_FUNCTIONS = (
    # logic and conversion
    exp.And, exp.Or, exp.Case, exp.If, exp.Coalesce, exp.Nullif, exp.Cast, exp.Exists, exp.Greatest, exp.Least,
    # totals
    exp.Count, exp.Sum, exp.Avg, exp.Min, exp.Max, exp.Median, exp.Quantile, exp.PercentileCont, exp.PercentileDisc, exp.Stddev, exp.StddevSamp,
    # comparing rows
    exp.RowNumber, exp.Rank, exp.DenseRank, exp.Lag, exp.Lead, exp.FirstValue, exp.LastValue, exp.Ntile,
    # numbers, text and dates
    exp.Abs, exp.Round, exp.Floor, exp.Ceil, exp.Lower, exp.Upper, exp.Trim, exp.Length, exp.Substring, exp.Concat,
    exp.StrPosition, exp.Extract, exp.TimestampTrunc, exp.DateTrunc,
)  # fmt: skip


class Checked(NamedTuple):
    sql: str
    """What runs, and what the reader sees: written again from what was parsed."""
    datasets: list[str]


def check_sql(sql: str, model: SemanticModel, side: Side) -> Checked:
    """Fill in the version and the days, or refuse the SQL.

    1. It is one SELECT.
    2. Nothing inside it writes or locks, not even in a WITH.
    3. It reads at least one table of the Ossie file, and otherwise only its own WITH names, each where it is valid.
    4. It calls only the functions listed above.
    5. Each table becomes the version and the days of this side, with only the columns that the Ossie file names. So the
       version and dates under an answer are always true.
    """
    query = _one_select(sql)
    if query.find(*NOT_READING):
        raise BadRequest("Only reading is allowed")
    if any(with_.args.get("recursive") for with_ in query.find_all(exp.With)):
        raise BadRequest("WITH RECURSIVE is not allowed")
    if refused := sorted(
        {_name(f) for f in query.find_all(exp.Func) if not isinstance(f, ALLOWED_FUNCTIONS)}
    ):
        raise BadRequest(f"These functions are not allowed: {refused}")
    tables = _tables_read(query, set(model.datasets))
    if not tables:
        raise BadRequest(f"The query reads no dataset. Available: {sorted(model.datasets)}")
    datasets = sorted({table.name for table in tables})
    every = any(
        not isinstance(star.parent, exp.Count) for star in query.find_all(exp.Star)
    )  # count(*) needs none
    columns = None if every else {column.name for column in query.find_all(exp.Column)}
    for table in tables:
        dataset = model.datasets[table.name]
        link = model.day_link(dataset.name)
        only = _only(dataset, columns, link.from_columns[0] if link else None, side)
        _ = table.replace(only.subquery(table.alias or table.name))
    return Checked(query.sql(dialect="duckdb", pretty=True), datasets)


def _one_select(sql: str) -> exp.Query:
    try:
        statements = sqlglot.parse(sql, dialect="duckdb")
    except SqlglotError as error:
        raise BadRequest(f"This isn't valid SQL: {str(error).splitlines()[0]}") from error
    if len(statements) != 1 or not isinstance(statements[0], exp.Query):
        raise BadRequest("Only one SELECT may run")
    return statements[0]


def _tables_read(query: exp.Query, datasets: set[str]) -> list[exp.Table]:
    """The real tables. A WITH name counts only inside the query that can see it, as in DuckDB."""
    own_names = {
        id(table)
        for scope in traverse_scope(query)
        for table in scope.tables
        if not table.db and table.name in scope.cte_sources
    }
    real = [table for table in query.find_all(exp.Table) if id(table) not in own_names]
    if query.find(exp.HistoricalData, exp.Version):
        raise BadRequest("Leave out AT: say which data you want with as_of")
    for table in real:
        if table.catalog not in ("", GOLD) or table.db not in ("", "ga") or table.name not in datasets:
            raise BadRequest(f"'{table.sql()}' is not a table you can read. Available: {sorted(datasets)}")
    return real


def _only(dataset: Dataset, columns: set[str] | None, day: str | None, side: Side) -> exp.Select:
    """The part of a table that the query may see. Without `columns`, everything that the Ossie file names."""
    named = [field.name for field in dataset.fields if columns is None or field.name in columns]
    shown = ", ".join(f'"{name}"' for name in named) or "1 AS nothing"  # count(*) needs no column
    days = (
        f' WHERE "{day}" BETWEEN {literal(side.period.start)} AND {literal(side.period.end)}' if day else ""
    )
    return sqlglot.parse_one(
        f"SELECT {shown} FROM {dataset.at(side.version)}{days}", dialect="duckdb", into=exp.Select
    )


def _name(function: exp.Func) -> str:
    return (
        function.name if isinstance(function, exp.Anonymous | exp.AnonymousAggFunc) else function.sql_name()
    )
