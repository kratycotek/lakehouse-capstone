"""Load Google Analytics sessions into bronze, one day per run."""

import datetime as dt

from airflow.sdk import Asset, dag, task

from lakehouse.alerts import log_failure
from lakehouse.bronze import load_day


@dag(
    schedule="@daily",
    start_date=dt.datetime(2016, 11, 30, tzinfo=dt.UTC),
    end_date=dt.datetime(2016, 12, 2, tzinfo=dt.UTC),
    catchup=True,  # the dates are in the past, so create the runs we "missed"
    default_args={"on_failure_callback": log_failure},  # applies to every task in this DAG
)
def ingest_ga():
    @task(
        pool="bronze_writer",
        retries=3,
        retry_delay=dt.timedelta(minutes=1),
        retry_exponential_backoff=2,
        execution_timeout=dt.timedelta(minutes=10),
        outlets=[Asset("bronze_sessions")],
    )
    def load(day: str) -> int:
        return load_day(dt.date.fromisoformat(day))

    load("{{ ds }}")


ingest_ga()
