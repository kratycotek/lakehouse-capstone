"""Give Power BI the new gold data, but only after it equals BigQuery and fits the Ossie file."""

import datetime as dt

from airflow.sdk import Asset, AssetOrTimeSchedule, CronTriggerTimetable, dag, task

from lakehouse import serving
from lakehouse.alerts import log_failure


@dag(
    schedule=AssetOrTimeSchedule(
        assets=[Asset("gold")],  # new data
        timetable=CronTriggerTimetable("30 6 * * *", timezone="UTC"),  # daily, for changes in the Ossie file
    ),
    start_date=dt.datetime(2016, 11, 1, tzinfo=dt.UTC),
    catchup=False,
    max_active_runs=1,  # two runs would fill the same new tables
    default_args={
        "on_failure_callback": log_failure,
        "retries": 2,  # BigQuery may be unreachable for a moment
        "retry_delay": dt.timedelta(minutes=2),
        "execution_timeout": dt.timedelta(minutes=15),
    },
)
def publish():
    @task
    def reconcile() -> int:
        return serving.reconcile()

    @task
    def check_ossie(gold_version: int) -> None:
        serving.check_ossie(gold_version)

    @task
    def copy(gold_version: int) -> None:
        serving.copy(gold_version)

    gold_version = reconcile()
    check_ossie(gold_version) >> copy(gold_version)


publish()
