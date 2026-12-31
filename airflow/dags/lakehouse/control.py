"""The control table: which bronze load and which SQL each day was built from. Silver and gold have their own."""

import datetime as dt
from collections.abc import Iterable

import duckdb

from lakehouse.period import chosen_period

Version = tuple[str, str]  # (bronze batch ID, rules version)


def _table(layer: str) -> str:
    # In the layer's own database, because one transaction can write to only one database.
    return f"{layer}.ga.load_control"


def ensure_table(con: duckdb.DuckDBPyConnection, layer: str) -> None:
    con.execute(f"CREATE SCHEMA IF NOT EXISTS {layer}.ga")
    con.execute(f"""
        CREATE TABLE IF NOT EXISTS {_table(layer)} (
            layer VARCHAR, day DATE, bronze_batch_id VARCHAR, rules_version VARCHAR,
            status VARCHAR, row_count BIGINT, run_id VARCHAR, recorded_at TIMESTAMPTZ
        )""")


def bronze_batches(con: duckdb.DuckDBPyConnection) -> dict[dt.date, str]:
    """Return the current batch ID of every day of the chosen period in bronze. Before the first load there are none."""
    period = chosen_period()
    try:
        rows = con.execute(
            "SELECT date, max(_batch_id) FROM bronze.ga.sessions WHERE date BETWEEN ? AND ? GROUP BY date",
            [period.first, period.last],
        ).fetchall()
    except duckdb.CatalogException:  # the table doesn't exist yet
        return {}
    return dict(rows)


def last_published(con: duckdb.DuckDBPyConnection, layer: str) -> dict[dt.date, Version]:
    """Return the published version of every day that this layer has now."""
    rows = con.execute(f"""
        SELECT day, bronze_batch_id, rules_version FROM (
            SELECT * FROM {_table(layer)} WHERE status IN ('published', 'removed')
            QUALIFY row_number() OVER (PARTITION BY day ORDER BY recorded_at DESC) = 1
        ) WHERE status = 'published'
    """).fetchall()
    return {day: (batch, version) for day, batch, version in rows}


def days_to_build(
    wanted: dict[dt.date, Version], published: dict[dt.date, Version]
) -> tuple[list[dt.date], list[dt.date]]:
    """Return the days never published, and the published days whose data or SQL has changed since."""
    new = [day for day in sorted(wanted) if day not in published]
    changed = [day for day in sorted(wanted) if day in published and published[day] != wanted[day]]
    return new, changed


def record(
    con: duckdb.DuckDBPyConnection,
    layer: str,
    day: dt.date,
    version: Version,
    status: str,
    row_count: int | None,
    run_id: str,
) -> None:
    """Add one row. Rows are never changed, so the table is also the history."""
    con.execute(
        f"INSERT INTO {_table(layer)} VALUES (?, ?, ?, ?, ?, ?, ?, now())",
        [layer, day, *version, status, row_count, run_id],
    )


# Every run builds in the same "candidates" tables. Without this, publishing an old run again would take the tables
# of a newer one. Rows are only added, because tables of one run are built at the same time.
def ensure_build_log(con: duckdb.DuckDBPyConnection, layer: str) -> None:
    con.execute(f"CREATE SCHEMA IF NOT EXISTS {layer}.candidates")
    con.execute(f"""
        CREATE TABLE IF NOT EXISTS {layer}.candidates.build_log (
            table_name VARCHAR, run_id VARCHAR, built_at TIMESTAMPTZ
        )""")


def start_build(con: duckdb.DuckDBPyConnection, layer: str, tables: Iterable[str], run_id: str) -> None:
    """Say that these tables are being replaced. If the build fails, no older run can publish what is left of them."""
    for table in tables:
        log_build(con, layer, table, f"{run_id} (not finished)")


def log_build(con: duckdb.DuckDBPyConnection, layer: str, table: str, run_id: str) -> None:
    con.execute(f"INSERT INTO {layer}.candidates.build_log VALUES (?, ?, now())", [table, run_id])


def check_builds(con: duckdb.DuckDBPyConnection, layer: str, tables: tuple[str, ...], run_id: str) -> None:
    """Fail if another run has built one of these tables since."""
    latest = dict(
        con.execute(
            f"SELECT table_name, arg_max(run_id, built_at) FROM {layer}.candidates.build_log GROUP BY ALL"
        ).fetchall()
    )
    if others := {table: latest.get(table) for table in tables if latest.get(table) != run_id}:
        raise RuntimeError(f"Nothing published: {run_id} did not build the current candidates, but {others}")
