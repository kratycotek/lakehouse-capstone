"""The control table: which bronze load and which SQL each silver day was built from."""

import datetime as dt

import duckdb

TABLE = "silver.ga.load_control"


def ensure_table(con: duckdb.DuckDBPyConnection) -> None:
    con.execute("CREATE SCHEMA IF NOT EXISTS silver.ga")
    con.execute(f"""
        CREATE TABLE IF NOT EXISTS {TABLE} (
            layer VARCHAR, day DATE, bronze_batch_id VARCHAR, rules_version VARCHAR,
            status VARCHAR, row_count BIGINT, run_id VARCHAR, recorded_at TIMESTAMPTZ
        )""")


def bronze_batches(con: duckdb.DuckDBPyConnection) -> dict[dt.date, str]:
    """Return the current batch ID of every day in bronze. Before the first load there are none."""
    try:
        rows = con.execute("SELECT date, max(_batch_id) FROM bronze.ga.sessions GROUP BY date").fetchall()
    except duckdb.CatalogException:  # the table doesn't exist yet
        return {}
    return dict(rows)


def last_published(con: duckdb.DuckDBPyConnection) -> dict[dt.date, tuple[str, str]]:
    """Return (batch ID, rules version) of the latest published version of every day."""
    rows = con.execute(f"""
        SELECT day, bronze_batch_id, rules_version FROM {TABLE}
        WHERE layer = 'silver' AND status = 'published'
        QUALIFY row_number() OVER (PARTITION BY day ORDER BY recorded_at DESC) = 1
    """).fetchall()
    return {day: (batch, version) for day, batch, version in rows}


def days_to_build(
    batches: dict[dt.date, str], published: dict[dt.date, tuple[str, str]], version: str
) -> tuple[list[dt.date], list[dt.date]]:
    """Return the days never published, and the published days whose data or SQL has changed since."""
    new = [day for day in sorted(batches) if day not in published]
    changed = [
        day for day in sorted(batches) if day in published and published[day] != (batches[day], version)
    ]
    return new, changed


def record(
    con: duckdb.DuckDBPyConnection,
    day: dt.date,
    batch: str,
    version: str,
    status: str,
    row_count: int | None,
    run_id: str,
) -> None:
    """Add one row. Rows are never changed, so the table is also the history."""
    con.execute(
        f"INSERT INTO {TABLE} VALUES ('silver', ?, ?, ?, ?, ?, ?, now())",
        [day, batch, version, status, row_count, run_id],
    )
