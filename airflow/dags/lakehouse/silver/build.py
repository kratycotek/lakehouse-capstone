"""Bring silver up to date. The transform DAG runs these steps as separate tasks:

find_days -> build_table (once per table) -> publish_days
"""

import datetime as dt
import logging
from dataclasses import dataclass, field

import duckdb

from lakehouse.lake import connect
from lakehouse.silver import control
from lakehouse.silver.dbt import TABLES, build_candidates, compile_models
from lakehouse.silver.fingerprint import rules_version

log = logging.getLogger(__name__)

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
    control.ensure_table(con)
    models = compile_models()
    if set(models) != set(TABLES):  # otherwise a new model would be built but never published
        raise RuntimeError(f"TABLES in build.py doesn't match the silver models in dbt: {sorted(models)}")
    version = rules_version(models)
    batches = control.bronze_batches(con)
    new, changed = control.days_to_build(batches, control.last_published(con), version)
    log.info("Silver rules %s: %s new day(s), %s changed day(s)", version, len(new), len(changed))
    if not new and not changed:
        return None
    days = sorted(new + changed)
    log.info("To build: %s", ", ".join(map(str, days)))
    return {"run_id": run_id, "version": version, "batches": {str(day): batches[day] for day in days}}


def build_table(plan: dict, table: str) -> None:
    """Build and test one table in silver.candidates, for all days in the plan."""
    if problems := build_candidates(_days(plan), table):
        raise RuntimeError(f"{table} failed: {'; '.join(problems)}")


def publish_days(plan: dict, all_tables_passed: bool) -> None:
    """Publish the candidates. If a table failed, publish only the good days and raise an error for the bad ones."""
    con = connect()
    batches = {dt.date.fromisoformat(day): batch for day, batch in plan["batches"].items()}
    run = Run(con, batches, plan["version"], plan["run_id"])
    previous = control.last_published(con)
    if all_tables_passed:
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
    problems = build_candidates(days)
    if not problems:
        publish(run, days)
        return
    if len(days) > 1:
        middle = len(days) // 2
        publish_good_days(run, days[:middle])
        publish_good_days(run, days[middle:])
        return
    day = days[0]
    log.error("%s failed: %s", day, "; ".join(problems))
    control.record(run.con, day, run.batches[day], run.version, "failed", None, run.run_id)
    run.failed.append(day)
    if len(run.failed) == MAX_BAD_DAYS:
        raise RuntimeError(f"Stopped: {_failure_message(run.failed)}. This looks like a mistake in the SQL.")


def publish(run: Run, days: list[dt.date]) -> None:
    """Replace these days in all three tables and record it, as one transaction: everything or nothing."""
    con = run.con
    these_days = "session_date IN (" + ", ".join(f"DATE '{day}'" for day in days) + ")"
    con.begin()
    try:
        for table in TABLES:
            candidate, target = f"silver.candidates.{table}", f"silver.ga.{table}"
            con.execute(f"CREATE TABLE IF NOT EXISTS {target} AS SELECT * FROM {candidate} LIMIT 0")
            add_new_columns(con, candidate, target)
            con.execute(f"DELETE FROM {target} WHERE {these_days}")
            con.execute(f"INSERT INTO {target} BY NAME SELECT * FROM {candidate} WHERE {these_days}")
        for day in days:
            rows = con.execute(
                "SELECT count(*) FROM silver.ga.slv_sessions WHERE session_date = ?", [day]
            ).fetchone()[0]
            control.record(con, day, run.batches[day], run.version, "published", rows, run.run_id)
        con.commit()
    except Exception:
        con.rollback()
        raise
    log.info("Published %s", ", ".join(map(str, days)))


def add_new_columns(con: duckdb.DuckDBPyConnection, candidate: str, target: str) -> None:
    """Add columns that only the candidate has. Days that aren't rebuilt show NULL there."""
    existing = {row[0] for row in con.execute(f"DESCRIBE {target}").fetchall()}
    for name, kind, *_ in con.execute(f"DESCRIBE {candidate}").fetchall():
        if name not in existing:
            con.execute(f'ALTER TABLE {target} ADD COLUMN "{name}" {kind}')
