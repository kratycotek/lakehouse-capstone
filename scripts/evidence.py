"""Show pruning, time travel and schema changes on the real tables. It only reads.

docker compose exec -T airflow-scheduler python - < scripts/evidence.py > docs/evidence-lakehouse.md
"""

import datetime as dt

from pyiceberg.expressions import EqualTo

from lakehouse.bronze.load import SESSIONS
from lakehouse.catalog import get_catalog
from lakehouse.lake import connect

DAY = dt.date(2016, 12, 1)


def table(header: list[str], rows: list[tuple]) -> None:
    print("|", " | ".join(header), "|")
    print("|", " | ".join("---" for _ in header), "|")
    for row in rows:
        print("|", " | ".join(f"{cell:,}" if isinstance(cell, int) else str(cell) for cell in row), "|")
    print()


def pruning() -> None:
    sessions = get_catalog().load_table(SESSIONS)
    print("## 1. Iceberg skips the months a query doesn't need\n")
    print(
        f"`{SESSIONS}` is partitioned by month: `{sessions.spec().fields[0]}`. Files that a scan plans to read:\n"
    )
    rows = []
    for name, scan in (
        ("all days", sessions.scan()),
        (f"date = {DAY}", sessions.scan(row_filter=EqualTo("date", DAY))),
    ):
        files = [task.file for task in scan.plan_files()]
        months = sorted({file.partition[0] for file in files})
        rows.append(
            (name, len(files), len(months), f"{sum(file.file_size_in_bytes for file in files) / 1e6:.1f} MB")
        )
    table(["Filter", "Files", "Months", "Size"], rows)

    plan = (
        connect()
        .execute(f"EXPLAIN ANALYZE SELECT count(*) FROM bronze.ga.sessions WHERE date = DATE '{DAY}'")
        .fetchall()[0][1]
    )
    kept = [
        line.strip("│ ").strip()
        for line in plan.splitlines()
        if any(w in line for w in ("Filters", "date=", "Files Read", "Files"))
    ]
    print(
        "DuckDB's own query plan for the same day:\n\n```text\n" + "\n".join(dict.fromkeys(kept)) + "\n```\n"
    )


def time_travel_iceberg() -> None:
    con = connect()
    print("## 2. Time travel in Iceberg (bronze)\n")
    versions = con.execute(
        "SELECT snapshot_id, timestamp_ms FROM iceberg_snapshots(bronze.ga.sessions) ORDER BY sequence_number"
    ).fetchall()
    rows = []
    for snapshot, at in (versions[0], versions[len(versions) // 2], versions[-1]):
        visits, days = con.execute(
            f"SELECT count(*), count(DISTINCT date) FROM bronze.ga.sessions AT (VERSION => {snapshot})"
        ).fetchone()
        rows.append((str(snapshot), f"{at:%Y-%m-%d %H:%M}", visits, days))
    print(
        f"{len(versions)} snapshots are kept. `SELECT count(*) FROM bronze.ga.sessions AT (VERSION => ...)`:\n"
    )
    table(["Snapshot", "Written (UTC)", "Visits", "Days"], rows)


def time_travel_ducklake() -> None:
    con = connect()
    print("## 3. Time travel and a schema change in DuckLake (gold)\n")
    versions = con.execute(
        "SELECT snapshot_id, snapshot_time FROM ducklake_snapshots('gold')"
        " WHERE changes::VARCHAR LIKE '%ga.agg_product_daily%' ORDER BY 1"
    ).fetchall()
    rows = []
    for version, at in versions:
        name = f"gold.ga.agg_product_daily AT (VERSION => {version})"
        count, revenue = con.execute(
            f"SELECT count(*), sum(product_revenue_usd)::DECIMAL(18, 2) FROM {name}"
        ).fetchone()
        columns = [column[0] for column in con.execute(f"SELECT * FROM {name} LIMIT 0").description]
        rows.append(
            (
                str(version),
                f"{at:%Y-%m-%d %H:%M}",
                count,
                f"${revenue:,}",
                len(columns),
                "yes" if "channel_key" in columns else "no",
            )
        )
    print(
        "On 30 December, the table got the columns channel, device and place. Old versions still have the old columns:\n"
    )
    table(["Version", "Written (UTC)", "Rows", "Product revenue", "Columns", "Has channel_key"], rows)


print(
    f"# Evidence from the running lakehouse\n\nMade by `scripts/evidence.py` on {dt.date.today():%-d %B %Y}.\n"
)
pruning()
time_travel_iceberg()
time_travel_ducklake()
