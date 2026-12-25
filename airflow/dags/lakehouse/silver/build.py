"""Bring silver up to date: build what changed, test it, and publish only what passed."""

import datetime as dt
import logging
import uuid
from dataclasses import dataclass

import duckdb

from lakehouse.lake import connect
from lakehouse.silver import control
from lakehouse.silver.dbt import build_candidates, compile_models
from lakehouse.silver.fingerprint import rules_version

log = logging.getLogger(__name__)

TABLES = ("slv_sessions", "slv_hits", "slv_hit_products")


@dataclass
class Run:
    con: duckdb.DuckDBPyConnection
    batches: dict[dt.date, str]  # read before building: if bronze changes meanwhile, the next run notices
    version: str
    run_id: str


def build_silver() -> None:
    con = connect()
    control.ensure_table(con)
    models = compile_models()
    if set(models) != set(TABLES):  # otherwise a new model would be built but never published
        raise RuntimeError(f"TABLES in build.py doesn't match the silver models in dbt: {sorted(models)}")
    run = Run(con, control.bronze_batches(con), rules_version(models), uuid.uuid4().hex)
    published = control.last_published(con)
    new, changed = control.days_to_build(run.batches, published, run.version)
    log.info("Silver rules %s: %s new day(s), %s changed day(s)", run.version, len(new), len(changed))

    failed = []
    for days in (new, changed):  # new data first, so a rebuild never delays it
        if days:
            failed += build_days(run, days)

    for day in failed:
        if day in published:
            log.warning("%s still shows its previous version, built with rules %s", day, published[day][1])
    if failed:
        raise RuntimeError(f"{len(failed)} day(s) failed their checks: {', '.join(map(str, failed))}")


def build_days(run: Run, days: list[dt.date]) -> list[dt.date]:
    """Build and publish these days. If a check fails, split them in half until the bad days stand alone."""
    problems = build_candidates(days)
    if not problems:
        publish(run, days)
        log.info("Published %s", ", ".join(map(str, days)))
        return []
    if len(days) == 1:
        log.error("%s failed: %s", days[0], "; ".join(problems))
        control.record(run.con, days[0], run.batches[days[0]], run.version, "failed", None, run.run_id)
        return days
    middle = len(days) // 2
    return build_days(run, days[:middle]) + build_days(run, days[middle:])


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


def add_new_columns(con: duckdb.DuckDBPyConnection, candidate: str, target: str) -> None:
    """Add columns that only the candidate has. Days that aren't rebuilt show NULL there."""
    existing = {row[0] for row in con.execute(f"DESCRIBE {target}").fetchall()}
    for name, kind, *_ in con.execute(f"DESCRIBE {candidate}").fetchall():
        if name not in existing:
            con.execute(f'ALTER TABLE {target} ADD COLUMN "{name}" {kind}')
