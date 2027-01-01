"""Read one day of Google Analytics sessions from BigQuery."""

import datetime as dt
import logging

import pyarrow as pa
from google.api_core.exceptions import NotFound
from google.cloud import bigquery

from lakehouse.period import Period

log = logging.getLogger(__name__)

MAX_BYTES = 100_000_000  # BigQuery refuses a query that would scan more than 100 MB

DATASET = "bigquery-public-data.google_analytics_sample"
# Every column of the source. Anything we don't need is dropped in silver, not here.
COLUMNS = (
    "visitorId",
    "visitNumber",
    "visitId",
    "visitStartTime",
    "date",
    "totals",
    "trafficSource",
    "device",
    "geoNetwork",
    "customDimensions",
    "hits",
    "fullVisitorId",
    "userId",
    "channelGrouping",
    "socialEngagementType",
)


def source_table(day: dt.date) -> str:
    return f"ga_sessions_{day:%Y%m%d}"


def _query(select: str, day: dt.date) -> pa.Table:
    config = bigquery.QueryJobConfig(
        query_parameters=[bigquery.ScalarQueryParameter("day", "STRING", f"{day:%Y%m%d}")],
        maximum_bytes_billed=MAX_BYTES,
    )
    sql = f"SELECT {select} FROM `{DATASET}.ga_sessions_*` WHERE _TABLE_SUFFIX = @day"
    client = bigquery.Client()
    # A dry run is free, and shows the cost in the log before anything is read.
    dry_run = bigquery.QueryJobConfig(query_parameters=config.query_parameters, dry_run=True)
    planned = client.query(sql, job_config=dry_run).total_bytes_processed
    log.info("%s: this query reads %.1f MB", day, planned / 1e6)
    return client.query(sql, job_config=config).to_arrow()


def available_days() -> Period:
    """The first and last day that Google has."""
    sql = f"SELECT MIN(_TABLE_SUFFIX), MAX(_TABLE_SUFFIX) FROM `{DATASET}.ga_sessions_*`"
    config = bigquery.QueryJobConfig(maximum_bytes_billed=MAX_BYTES)
    [(first, last)] = bigquery.Client().query(sql, job_config=config).result()
    return Period(*(dt.datetime.strptime(day, "%Y%m%d").date() for day in (first, last)))


def check_source_columns(day: dt.date) -> None:
    """Warn if the source has columns we don't know about. Fail if one we need is gone."""
    try:
        table = bigquery.Client().get_table(f"{DATASET}.{source_table(day)}")
    except NotFound:
        log.warning("%s does not exist in BigQuery", source_table(day))
        return
    found = {field.name for field in table.schema}
    if new := found - set(COLUMNS):
        log.warning("%s has new columns that we do not load: %s", source_table(day), sorted(new))
    if missing := set(COLUMNS) - found:
        raise RuntimeError(f"{source_table(day)} no longer has these columns: {sorted(missing)}")


def extract_day(day: dt.date) -> pa.Table:
    """Return every session of one day, with hits still nested."""
    check_source_columns(day)
    return _query(", ".join(COLUMNS), day)


def count_source_rows(day: dt.date) -> int:
    """Ask BigQuery for the row count separately, so it can check what extract_day returned."""
    return _query("COUNT(*) AS n", day)["n"][0].as_py()
