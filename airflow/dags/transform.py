"""Turn bronze into silver, and silver into gold."""

import datetime as dt

from airflow.providers.standard.operators.empty import EmptyOperator
from airflow.sdk import Asset, AssetOrTimeSchedule, CronTriggerTimetable, dag, task, task_group

from lakehouse import gold as gold_layer
from lakehouse import silver as silver_layer
from lakehouse.alerts import log_failure

DBT_POOL = "dbt"  # each dbt task can use 2 GB, so the pool limits how many run at once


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
        # An empty result skips the rest of silver, but not gold: gold's own SQL may have changed.
        @task.short_circuit(ignore_downstream_trigger_rules=False)
        def find_days(this_run: str) -> dict | None:  # Airflow reserves the name run_id
            return silver_layer.find_days(this_run)

        @task(pool=DBT_POOL)
        def build(plan: dict, table: str) -> bool:
            silver_layer.build_table(plan, table)
            return True

        # Runs even if a table failed, to publish the good days, but not if find_days failed.
        # No retry: the next hourly run tries the bad days again.
        @task(trigger_rule="all_done_min_one_success", retries=0, pool=DBT_POOL)
        def publish(plan: dict, all_tables_passed: bool | None) -> None:
            silver_layer.publish_days(plan, all_tables_passed=bool(all_tables_passed))

        plan = find_days("{{ run_id }}")
        previous = None
        for table in silver_layer.TABLES:
            built = build.override(task_id=table)(plan, table)
            if previous is not None:
                previous >> built
            previous = built
        published = publish(plan, previous)
        # Airflow judges a run by its last tasks. Without this one, a good gold would hide a failed silver.
        published >> EmptyOperator(task_id="passed")
        return published

    @task_group
    def gold():
        @task.short_circuit(trigger_rule="all_done")  # silver may be skipped, or have failed for one bad day
        def find_days(this_run: str) -> dict | None:
            return gold_layer.find_days(this_run)

        @task(pool=DBT_POOL)
        def build(plan: dict, table: str) -> None:
            gold_layer.build_table(plan, table)

        # No retries: the same data gives the same answer. The next hourly run tries again.
        @task(pool=DBT_POOL, retries=0)
        def check(plan: dict) -> None:
            gold_layer.check(plan)

        @task(pool=DBT_POOL, outlets=[Asset("gold")])  # starts the publish DAG
        def publish(plan: dict) -> None:
            gold_layer.publish(plan)

        plan = find_days("{{ run_id }}")

        @task_group
        def dimensions():
            for table in gold_layer.DIMENSIONS:
                build.override(task_id=table)(plan, table)

        @task_group
        def facts():
            first, *others = [build.override(task_id=table)(plan, table) for table in gold_layer.FACTS]
            first >> others  # they take their keys from fct_sessions

        @task_group
        def daily():
            for table in gold_layer.DAILY:
                build.override(task_id=table)(plan, table)

        dimensions() >> facts() >> daily() >> check(plan) >> publish(plan)

    silver() >> gold()


transform()
