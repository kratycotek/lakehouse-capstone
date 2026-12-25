"""Turn bronze into silver. Gold will be a second group in this DAG."""

import datetime as dt

from airflow.sdk import Asset, AssetOrTimeSchedule, CronTriggerTimetable, dag, task, task_group

from lakehouse import silver as silver_layer
from lakehouse.alerts import log_failure


@dag(
    schedule=AssetOrTimeSchedule(
        assets=[Asset("bronze_sessions")],  # new data
        timetable=CronTriggerTimetable(
            "0 * * * *", timezone="UTC"
        ),  # every hour, for SQL changes and failed days
        batch_asset_events=True,  # loading many days starts a few runs, not one per day
    ),
    start_date=dt.datetime(2016, 11, 30, tzinfo=dt.UTC),
    catchup=False,
    max_active_runs=1,  # two runs would overwrite each other's candidates
    default_args={
        "on_failure_callback": log_failure,
        "retries": 1,
        "retry_delay": dt.timedelta(minutes=5),
        "execution_timeout": dt.timedelta(minutes=30),
    },
)
def transform():
    @task_group
    def silver():
        @task.short_circuit  # an empty result skips all the tasks below
        def find_days(this_run: str) -> dict | None:  # Airflow reserves the name run_id
            return silver_layer.find_days(this_run)

        @task
        def build(plan: dict, table: str) -> bool:
            silver_layer.build_table(plan, table)
            return True

        # Runs even if a table failed, to publish the good days, but not if find_days failed.
        # No retry: the next hourly run tries the bad days again.
        @task(trigger_rule="all_done_min_one_success", retries=0)
        def publish(plan: dict, all_tables_passed: bool | None) -> None:
            silver_layer.publish_days(plan, all_tables_passed=bool(all_tables_passed))

        plan = find_days("{{ run_id }}")
        previous = None
        for table in silver_layer.TABLES:
            built = build.override(task_id=table)(plan, table)
            if previous is not None:
                previous >> built
            previous = built
        publish(plan, previous)

    silver()


transform()
