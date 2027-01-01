"""Compare gold with Google's own totals, for every day."""

import datetime as dt
import logging
from decimal import Decimal

import duckdb
from google.cloud import bigquery

from lakehouse import control
from lakehouse.bronze.extract import DATASET, MAX_BYTES
from lakehouse.lake import attach_gold_at, connect
from lakehouse.period import chosen_period

log = logging.getLogger(__name__)

METRICS = ("sessions", "orders", "revenue")

Totals = dict[dt.date, tuple]  # one value per metric


def reconcile() -> int:
    """Store the comparison in gold.ga.reconciliation and fail if anything differs.

    Return the version of gold that was compared, so exactly that version is copied, even if gold changes meanwhile.
    """
    con = connect()
    version = con.execute("SELECT max(snapshot_id) FROM ducklake_snapshots('gold')").fetchone()[0]
    attach_gold_at(con, version)
    period, loaded = chosen_period(), control.bronze_batches(con)
    if not loaded:
        raise RuntimeError(f"No day of the period {period} is loaded yet")
    if late := late_days(loaded, control.last_published(con, "checked_gold")):
        raise RuntimeError(f"Gold doesn't have the latest load of {len(late)} day(s): {', '.join(late[:10])}")
    # Google says which days there must be, from the first day of the period to our newest one. So a day that we never
    # loaded is found, and the days after the newest one are simply not there yet.
    newest = max(loaded)
    if newest < period.last:
        log.warning("Loaded until %s. The period goes on until %s", newest, period.last)
    gold = gold_totals(con)
    rows = compare(google_totals(period.first, newest), gold)
    store(con, rows)
    if different := [row for row in rows if row[4] != 0]:
        lines = [
            f"{day} {metric}: Google {google}, gold {ours}" for day, metric, google, ours, _ in different
        ]
        raise RuntimeError(f"{len(different)} difference(s) with BigQuery: " + "; ".join(lines[:10]))
    log.info("Gold version %s equals BigQuery: %s days, %s", version, len(gold), ", ".join(METRICS))
    return version


def late_days(loaded: dict[dt.date, str], published: dict[dt.date, control.Version]) -> list[str]:
    """Return the days that gold built from an older load, or not at all.

    Equal totals can't show this: a corrected day can have the same number of visits and orders.
    """
    return [str(day) for day in sorted(loaded) if day not in published or published[day][0] != loaded[day]]


def google_totals(first: dt.date, last: dt.date) -> Totals:
    """Ask BigQuery directly. This doesn't use our own tables, so it can find mistakes in any layer."""
    sql = f"""
        SELECT
            PARSE_DATE('%Y%m%d', _TABLE_SUFFIX) AS day,
            IFNULL(SUM(totals.visits), 0) AS sessions,
            IFNULL(SUM(totals.transactions), 0) AS orders,
            ROUND(CAST(IFNULL(SUM(totals.totalTransactionRevenue), 0) AS NUMERIC) / 1000000, 2) AS revenue
        FROM `{DATASET}.ga_sessions_*`
        WHERE _TABLE_SUFFIX BETWEEN @first AND @last
        GROUP BY day"""
    config = bigquery.QueryJobConfig(
        query_parameters=[
            bigquery.ScalarQueryParameter("first", "STRING", f"{first:%Y%m%d}"),
            bigquery.ScalarQueryParameter("last", "STRING", f"{last:%Y%m%d}"),
        ],
        maximum_bytes_billed=MAX_BYTES,
    )
    return {row[0]: tuple(row[1:]) for row in bigquery.Client().query(sql, job_config=config).result()}


def gold_totals(con: duckdb.DuckDBPyConnection) -> Totals:
    rows = con.execute("""
        SELECT session_date, sum(visits), sum(transactions), sum(revenue_usd)
        FROM checked_gold.ga.fct_sessions GROUP BY session_date
    """).fetchall()
    return {row[0]: tuple(row[1:]) for row in rows}


def compare(google: Totals, gold: Totals) -> list[tuple]:
    """Return (day, metric, google, gold, difference). A day that is missing on one side counts as 0 there."""
    nothing = (0,) * len(METRICS)
    rows = []
    for day in sorted(google.keys() | gold.keys()):
        for metric, theirs, ours in zip(
            METRICS, google.get(day, nothing), gold.get(day, nothing), strict=True
        ):
            rows.append((day, metric, Decimal(theirs), Decimal(ours), Decimal(ours) - Decimal(theirs)))
    return rows


def store(con: duckdb.DuckDBPyConnection, rows: list[tuple]) -> None:
    """Keep only the latest comparison. DuckLake remembers the older ones."""
    con.begin()
    try:
        con.execute("""
            CREATE OR REPLACE TABLE gold.ga.reconciliation (
                day DATE, metric VARCHAR, bigquery DECIMAL(18, 2), gold DECIMAL(18, 2), difference DECIMAL(18, 2),
                checked_at TIMESTAMPTZ
            )""")
        con.executemany("INSERT INTO gold.ga.reconciliation VALUES (?, ?, ?, ?, ?, now())", rows)
        con.commit()
    except Exception:
        con.rollback()
        raise
