"""Read one day of Google Analytics sessions from BigQuery."""

import datetime as dt

import pyarrow as pa
from google.cloud import bigquery

MAX_BYTES = 100_000_000  # BigQuery refuses a query that would scan more than 100 MB

SOURCE = "`bigquery-public-data.google_analytics_sample.ga_sessions_*`"
COLUMNS = (
    "fullVisitorId, visitId, visitNumber, visitStartTime, date, "
    "channelGrouping, totals, trafficSource, device, geoNetwork, hits"
)


def source_table(day: dt.date) -> str:
    return f"ga_sessions_{day:%Y%m%d}"


def _query(select: str, day: dt.date) -> pa.Table:
    config = bigquery.QueryJobConfig(
        query_parameters=[bigquery.ScalarQueryParameter("day", "STRING", f"{day:%Y%m%d}")],
        maximum_bytes_billed=MAX_BYTES,
    )
    sql = f"SELECT {select} FROM {SOURCE} WHERE _TABLE_SUFFIX = @day"
    return bigquery.Client().query(sql, job_config=config).to_arrow()


def extract_day(day: dt.date) -> pa.Table:
    """Return every session of one day, with hits still nested."""
    return _query(COLUMNS, day)


def count_source_rows(day: dt.date) -> int:
    """Ask BigQuery for the row count separately, so it can check what extract_day returned."""
    return _query("COUNT(*) AS n", day)["n"][0].as_py()
