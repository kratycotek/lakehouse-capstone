"""Bring gold up to date. The transform DAG runs these steps as separate tasks:

find_days -> build_table (once per table) -> check -> publish

Gold is published completely or not at all, because its tables are read together (decision 21).
"""

import datetime as dt
import json
import logging

from lakehouse import control, dbt
from lakehouse.fingerprint import rules_version
from lakehouse.lake import add_new_columns, connect, has_other_types

log = logging.getLogger(__name__)

# Rebuilt completely each time, because one row can summarize many days. They don't need each other.
DIMENSIONS = (
    "dim_date",
    "dim_ecommerce_action",
    "dim_visitor",
    "dim_channel",
    "dim_device",
    "dim_geography",
    "dim_page",
    "dim_product",
)
# Only the changed days. The first fact gives the others their keys.
FACTS = ("fct_sessions", "fct_transactions", "fct_hits", "fct_product_events")
DAILY = ("agg_daily_channel", "agg_funnel_daily", "agg_product_daily")


def find_days(run_id: str) -> dict | None:
    """Return the days whose silver data or gold SQL changed since they were published, or None if there are none."""
    con = connect()
    for layer in ("silver", "gold"):
        control.ensure_table(con, layer)
    control.ensure_build_log(con, "gold")  # here, so parallel tasks don't all try it
    models = dbt.compile_models("gold")
    if set(models) != {*DIMENSIONS, *FACTS, *DAILY}:  # a new model must be named above, or it isn't published
        raise RuntimeError(f"The table names in gold/build.py don't match the gold models: {sorted(models)}")
    gold_rules = rules_version(models)
    # A day can still have older silver rules, so its version names both.
    wanted = {
        day: (batch, f"{silver_rules}-{gold_rules}")
        for day, (batch, silver_rules) in control.last_published(con, "silver").items()
    }
    published = control.last_published(con, "gold")
    new, changed = control.days_to_build(wanted, published)
    removed = sorted(published.keys() - wanted.keys())  # the period changed
    if removed and wanted:
        # Building every day again replaces whole tables, so the old days and the new ones change places at once.
        log.info("%s day(s) are no longer in silver, so gold is built again completely", len(removed))
        new, changed = [], sorted(wanted)
    log.info("Gold rules %s: %s new day(s), %s changed day(s)", gold_rules, len(new), len(changed))
    if not new and not changed:
        return None
    days = sorted(new + changed)
    log.info("To build: %s", ", ".join(map(str, days)))
    return {
        "run_id": run_id,
        "versions": {str(day): wanted[day] for day in days},
        "all_days": len(days) == len(wanted),
        "removed": {str(day): published[day] for day in removed},
    }


def build_table(plan: dict, table: str) -> None:
    """Build one table in gold.candidates and run the tests that need only this table."""
    control.start_build(connect(), "gold", [table], plan["run_id"])
    _run_dbt(plan, "build", "--select", table, "--indirect-selection", "cautious")
    control.log_build(connect(), "gold", table, plan["run_id"])


def check(plan: dict) -> None:
    """Run every gold test on the finished candidates, also the ones that compare tables."""
    _run_dbt(plan, "test", "--select", "gold")


def publish(plan: dict) -> None:
    """Make all candidates visible and record the days, as one transaction: everything or nothing."""
    con = connect()
    control.check_builds(con, "gold", (*DIMENSIONS, *FACTS, *DAILY), plan["run_id"])
    versions = {dt.date.fromisoformat(day): tuple(version) for day, version in plan["versions"].items()}
    these_days = "session_date IN (" + ", ".join(f"DATE '{day}'" for day in versions) + ")"
    con.begin()
    try:
        for table in (*DIMENSIONS, *FACTS, *DAILY):
            candidate, target = f"gold.candidates.{table}", f"gold.ga.{table}"
            if table in DIMENSIONS or plan["all_days"]:
                con.execute(f"CREATE OR REPLACE TABLE {target} AS SELECT * FROM {candidate}")
                continue
            if has_other_types(con, candidate, target):
                raise RuntimeError(f"{table}: a column has a new type, so every day must be rebuilt together")
            add_new_columns(con, candidate, target)
            con.execute(f"DELETE FROM {target} WHERE {these_days}")
            con.execute(f"INSERT INTO {target} BY NAME SELECT * FROM {candidate} WHERE {these_days}")
        rows = dict(
            con.execute("SELECT session_date, count(*) FROM gold.ga.fct_sessions GROUP BY ALL").fetchall()
        )
        for day, version in versions.items():
            control.record(con, "gold", day, version, "published", rows.get(day, 0), plan["run_id"])
        for day, version in plan["removed"].items():
            control.record(
                con, "gold", dt.date.fromisoformat(day), tuple(version), "removed", 0, plan["run_id"]
            )
        con.commit()
    except Exception:
        con.rollback()
        raise
    log.info("Published %s", ", ".join(map(str, versions)))


def restore(version: int) -> None:
    """Make an older version of gold the current one: all tables and their control table, or nothing.

    The control table goes back too, so the next transform still builds what is different from bronze or the SQL.
    """
    con = connect()
    con.begin()
    try:
        for table in (*DIMENSIONS, *FACTS, *DAILY, "load_control"):
            name = f"gold.ga.{table}"
            con.execute(f"CREATE OR REPLACE TABLE {name} AS SELECT * FROM {name} AT (VERSION => {version})")
        con.commit()
    except Exception:
        con.rollback()
        raise
    log.info("Gold is back at version %s", version)


def build_gold(run_id: str) -> None:
    """Do all steps at once, without Airflow. dbt starts once for all tables, which is much faster."""
    if plan := find_days(run_id):
        con = connect()
        control.start_build(con, "gold", (*DIMENSIONS, *FACTS, *DAILY), run_id)
        _run_dbt(plan, "build", "--select", "gold", "--indirect-selection", "cautious")
        for table in (*DIMENSIONS, *FACTS, *DAILY):
            control.log_build(con, "gold", table, run_id)
        check(plan)
        publish(plan)


def _run_dbt(plan: dict, command: str, *options: str) -> None:
    settings = {"gold_schema": "candidates", "days": list(plan["versions"])}
    if problems := dbt.problems(command, *options, "--vars", json.dumps(settings)):
        raise RuntimeError(f"Gold keeps its previous version. Failed: {'; '.join(problems)}")
