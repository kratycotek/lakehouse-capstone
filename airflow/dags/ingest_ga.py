"""Load Google Analytics sessions into bronze, one day per run."""

import datetime as dt

from airflow.sdk import Asset, dag, task


@dag(
    schedule="@daily",
    start_date=dt.datetime(2016, 11, 30, tzinfo=dt.UTC),
    end_date=dt.datetime(2016, 12, 2, tzinfo=dt.UTC),
    catchup=True,  # the dates are in the past, so create the runs we "missed"
)
def ingest_ga():
    @task(
        pool="bronze_writer",  # one slot: only one day is written at a time, in backfills too
        retries=3,
        retry_delay=dt.timedelta(minutes=1),
        retry_exponential_backoff=2,  # each wait is about twice the one before
        execution_timeout=dt.timedelta(minutes=10),
        outlets=[Asset("bronze_sessions")],  # later, this triggers silver and gold
    )
    def load(day: str) -> int:
        from lakehouse.bronze import load_day  # imported here so that parsing the DAG stays fast

        return load_day(dt.date.fromisoformat(day))

    load("{{ ds }}")  # Airflow replaces this with the run's date, like "2016-12-01"


ingest_ga()
