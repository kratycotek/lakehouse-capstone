"""The control table: which bronze load and which SQL each day was built from. Silver and gold have their own."""

import datetime as dt

import duckdb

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
    """Return the current batch ID of every day in bronze. Before the first load there are none."""
    try:
        rows = con.execute("SELECT date, max(_batch_id) FROM bronze.ga.sessions GROUP BY date").fetchall()
    except duckdb.CatalogException:  # the table doesn't exist yet
        return {}
    return dict(rows)


def last_published(con: duckdb.DuckDBPyConnection, layer: str) -> dict[dt.date, Version]:
    """Return the latest published version of every day in this layer."""
    rows = con.execute(f"""
        SELECT day, bronze_batch_id, rules_version FROM {_table(layer)}
        WHERE status = 'published'
        QUALIFY row_number() OVER (PARTITION BY day ORDER BY recorded_at DESC) = 1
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
