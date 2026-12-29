"""Check the free SQL of run_readonly_sql by parsing it. The read-only login is the second lock."""

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

from analyst.semantic.compiler import SCHEMA
from analyst.semantic.request import BadRequest

NOT_READING = (exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.Into, exp.Lock)


def check_sql(sql: str, tables: set[str]) -> str:
    """Return the SQL, written again from what was parsed, or refuse it.

    1. It is one SELECT.
    2. Nothing inside it writes or locks, not even in a WITH.
    3. It reads only the tables of the Ossie file, or its own WITH names.
    4. It calls only standard functions: the parser doesn't know PostgreSQL's own ones, such as pg_read_file.
    """
    try:
        statements = sqlglot.parse(sql, dialect="postgres")
    except SqlglotError as error:
        raise BadRequest(f"This isn't valid SQL: {str(error).splitlines()[0]}") from error
    if len(statements) != 1 or not isinstance(statements[0], exp.Query):
        raise BadRequest("Only one SELECT may run")
    query = statements[0]
    if query.find(*NOT_READING):
        raise BadRequest("Only reading is allowed")
    if unknown := sorted({f.name for f in query.find_all(exp.Anonymous, exp.AnonymousAggFunc)}):
        raise BadRequest(f"These functions are not allowed: {unknown}")
    own_names = {cte.alias for cte in query.find_all(exp.CTE)}
    if any(name.startswith("pg_") for name in own_names):
        raise BadRequest("Names may not start with pg_")
    for table in query.find_all(exp.Table):
        known = table.name in tables and table.db in ("", SCHEMA)
        if table.catalog or not (known or (not table.db and table.name in own_names)):
            raise BadRequest(f"'{table.sql()}' is not a table you can read. Available: {sorted(tables)}")
    return query.sql(dialect="postgres", pretty=True)
