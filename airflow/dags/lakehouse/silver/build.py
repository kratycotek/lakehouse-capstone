"""Bring silver up to date. The transform DAG runs these steps as separate tasks:

find_days -> build_table (once per table) -> publish_days
"""

import datetime as dt
import json
import logging
from dataclasses import dataclass, field

import duckdb

from lakehouse import control, dbt
from lakehouse.fingerprint import rules_version
from lakehouse.lake import add_new_columns, connect, has_other_types
from lakehouse.period import Period, chosen_period

log = logging.getLogger(__name__)

# From the top of the hierarchy to the bottom. A new level needs its dbt model and its name here, nothing else.
TABLES = ("slv_sessions", "slv_hits", "slv_hit_products")
MAX_BAD_DAYS = 3  # this many looks like a mistake in the SQL, not in the data


@dataclass
class Run:
    con: duckdb.DuckDBPyConnection
    batches: dict[dt.date, str]  # the days to build, and the bronze load each one is built from
    version: str
    run_id: str
    failed: list[dt.date] = field(default_factory=list)


def find_days(run_id: str) -> dict | None:
    """Return the days that are in bronze but not finished in silver, or None if there are none.

    The result is plain text, because Airflow passes it from task to task. Reading the bronze loads here, before
    building, means that if bronze changes meanwhile, the next run notices.
    """
    con = connect()
    control.ensure_table(con, "silver")
    control.ensure_build_log(con, "silver")
    models = dbt.compile_models("silver")
    if set(models) != set(TABLES):  # otherwise a new model would be built but never published
        raise RuntimeError(f"TABLES in build.py doesn't match the silver models in dbt: {sorted(models)}")
    version = rules_version(models)
    remove_days_outside(con, chosen_period(), run_id)
    batches = control.bronze_batches(con)
    wanted = {day: (batch, version) for day, batch in batches.items()}
    new, changed = control.days_to_build(wanted, control.last_published(con, "silver"))
    log.info("Silver rules %s: %s new day(s), %s changed day(s)", version, len(new), len(changed))
    if not new and not changed:
        return None
    days = sorted(new + changed)
    log.info("To build: %s", ", ".join(map(str, days)))
    return {"run_id": run_id, "version": version, "batches": {str(day): batches[day] for day in days}}


def remove_days_outside(con: duckdb.DuckDBPyConnection, period: Period, run_id: str) -> None:
    """After a change of the period, forget the days that are no longer in it. Bronze keeps them."""
    published = control.last_published(con, "silver")
    outside = {day: version for day, version in published.items() if day not in period}
    if not outside:
        return
    con.begin()
    try:
        for table in TABLES:
            con.execute(
                f"DELETE FROM silver.ga.{table} WHERE session_date NOT BETWEEN ? AND ?",
                [period.first, period.last],
            )
        for day, version in outside.items():
            control.record(con, "silver", day, version, "removed", 0, run_id)
        con.commit()
    except Exception:
        con.rollback()
        raise
    log.info("Removed %s day(s) outside the period %s", len(outside), period)


def build_table(plan: dict, table: str) -> None:
    """Build and test one table in silver.candidates, for all days in the plan."""
    control.start_build(connect(), "silver", [table], plan["run_id"])
    if problems := build_candidates(_days(plan), table):
        raise RuntimeError(f"{table} failed: {'; '.join(problems)}")
    control.log_build(connect(), "silver", table, plan["run_id"])


def build_candidates(days: list[dt.date], table: str | None = None) -> list[str]:
    """Build and test these days in silver.candidates: one table, or all of them.

    Return what went wrong; an empty list means all good.
    """
    settings = {"silver_schema": "candidates", "days": [day.isoformat() for day in days]}
    # A test that compares two tables runs with the later one, because by then both are ready.
    # Tests that compare silver with gold run with gold.
    later = TABLES[TABLES.index(table) + 1 :] if table else ()
    return dbt.problems(
        "build", "--select", table or "silver", "--exclude", "gold", *later, "--vars", json.dumps(settings)
    )


def publish_days(plan: dict, all_tables_passed: bool) -> None:
    """Publish the candidates. If a table failed, publish only the good days and raise an error for the bad ones."""
    con = connect()
    batches = {dt.date.fromisoformat(day): batch for day, batch in plan["batches"].items()}
    run = Run(con, batches, plan["version"], plan["run_id"])
    previous = control.last_published(con, "silver")
    if all_tables_passed:
        control.check_builds(con, "silver", TABLES, run.run_id)
        publish(run, list(batches))
        return
    try:
        publish_good_days(run, list(batches))
    finally:  # also when it stopped early
        for day in run.failed:
            if day in previous:
                log.warning("%s still shows its previous version, built with rules %s", day, previous[day][1])
    if run.failed:
        raise RuntimeError(_failure_message(run.failed))


def build_silver(run_id: str) -> None:
    """Do all steps at once, without Airflow."""
    if plan := find_days(run_id):
        publish_days(plan, all_tables_passed=False)  # no tables built yet, so this builds them all


def _failure_message(failed: list[dt.date]) -> str:
    return f"{len(failed)} day(s) failed their checks: {', '.join(map(str, failed))}"


def _days(plan: dict) -> list[dt.date]:
    return [dt.date.fromisoformat(day) for day in plan["batches"]]


def publish_good_days(run: Run, days: list[dt.date]) -> None:
    """Build and publish these days. If a check fails, split them in half until the bad days stand alone."""
    control.start_build(run.con, "silver", TABLES, run.run_id)
    problems = build_candidates(days)
    if not problems:
        for table in TABLES:
            control.log_build(run.con, "silver", table, run.run_id)
        publish(run, days)
        return
    if len(days) > 1:
        middle = len(days) // 2
        publish_good_days(run, days[:middle])
        publish_good_days(run, days[middle:])
        return
    day = days[0]
    log.error("%s failed: %s", day, "; ".join(problems))
    control.record(run.con, "silver", day, (run.batches[day], run.version), "failed", None, run.run_id)
    run.failed.append(day)
    if len(run.failed) == MAX_BAD_DAYS:
        raise RuntimeError(f"Stopped: {_failure_message(run.failed)}. This looks like a mistake in the SQL.")


def check_batches(run: Run, days: list[dt.date]) -> None:
    """Fail if a table was built from another bronze load than planned: bronze can change while silver is built."""
    planned = {(day, run.batches[day]) for day in days}
    for table in TABLES:
        found = set(
            run.con.execute(
                f"SELECT DISTINCT session_date, bronze_batch_id FROM silver.candidates.{table}"
            ).fetchall()
        )
        missing = planned - found if table == TABLES[0] else set()  # a day can be without hits or products
        if other := (found - planned) | missing:
            days_changed = sorted({str(day) for day, _ in other})
            raise RuntimeError(
                f"{table} doesn't have the planned bronze loads of {days_changed}. The next run builds them again."
            )


def publish(run: Run, days: list[dt.date]) -> None:
    """Replace these days in all three tables and record it, as one transaction: everything or nothing."""
    con = run.con
    check_batches(run, days)
    these_days = "session_date IN (" + ", ".join(f"DATE '{day}'" for day in days) + ")"
    con.begin()
    try:
        for table in TABLES:
            candidate, target = f"silver.candidates.{table}", f"silver.ga.{table}"
            con.execute(f"CREATE TABLE IF NOT EXISTS {target} AS SELECT * FROM {candidate} LIMIT 0")
            if has_other_types(con, candidate, target):
                kept = con.execute(f"SELECT count(*) FROM {target} WHERE NOT ({these_days})").fetchone()[0]
                if kept:  # one table can't have two types, so all days must change together
                    raise RuntimeError(
                        f"{table}: a column has a new type, but not every day passed the checks"
                    )
                con.execute(f"CREATE OR REPLACE TABLE {target} AS SELECT * FROM {candidate}")
                continue
            add_new_columns(con, candidate, target)
            con.execute(f"DELETE FROM {target} WHERE {these_days}")
            con.execute(f"INSERT INTO {target} BY NAME SELECT * FROM {candidate} WHERE {these_days}")
        for day in days:
            rows = con.execute(
                "SELECT count(*) FROM silver.ga.slv_sessions WHERE session_date = ?", [day]
            ).fetchone()[0]
            control.record(con, "silver", day, (run.batches[day], run.version), "published", rows, run.run_id)
        con.commit()
    except Exception:
        con.rollback()
        raise
    log.info("Published %s", ", ".join(map(str, days)))
