"""Weekly cleaning of bronze, silver and gold. The order matters: a file can only go when no version uses it."""

import datetime as dt

from airflow.sdk import CronTriggerTimetable, dag, task, task_group

from lakehouse import maintenance as steps
from lakehouse.alerts import log_failure

# While bronze is cleaned, nothing can load. While silver or gold is cleaned, no dbt task can run.
BRONZE = {"pool": "bronze_writer"}
LAKE = {"pool": "dbt", "pool_slots": 2}
NOW = "{{ dag_run.run_after.isoformat() }}"


@dag(
    schedule=CronTriggerTimetable("0 5 * * 1", timezone="UTC"),  # Mondays
    start_date=dt.datetime(2016, 11, 1, tzinfo=dt.UTC),
    catchup=False,
    max_active_runs=1,
    default_args={
        "on_failure_callback": log_failure,
        "retries": 1,
        "retry_delay": dt.timedelta(minutes=5),
        "execution_timeout": dt.timedelta(minutes=30),
    },
)
def maintenance():
    @task_group
    def bronze():
        @task(**BRONZE)
        def merge_files() -> dict:
            return steps.merge_bronze()

        @task(**BRONZE)
        def expire_versions(now: str) -> dict:
            return steps.expire_bronze(dt.datetime.fromisoformat(now))

        @task(**BRONZE)
        def delete_files(now: str) -> dict:
            return steps.clean_bronze(dt.datetime.fromisoformat(now))

        merge_files() >> expire_versions(NOW) >> delete_files(NOW)

    def lake_group(layer: str):
        @task_group(group_id=layer)
        def group():
            @task(**LAKE)
            def merge_files() -> dict:
                return steps.merge_lake(layer)

            @task(**LAKE)
            def expire_versions(now: str) -> dict:
                return steps.expire_lake(layer, dt.datetime.fromisoformat(now))

            @task(**LAKE)
            def delete_files(now: str) -> dict:
                return steps.clean_lake(layer, dt.datetime.fromisoformat(now))

            merge_files() >> expire_versions(NOW) >> delete_files(NOW)

        return group()

    # One layer at a time: together they need almost all the memory that Docker has.
    bronze() >> lake_group("silver") >> lake_group("gold")


maintenance()
