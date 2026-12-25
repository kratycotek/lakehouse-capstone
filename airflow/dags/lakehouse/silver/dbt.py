"""The two dbt commands silver needs. Each runs as its own process, so its memory is freed afterwards."""

import datetime as dt
import json
import logging
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

log = logging.getLogger(__name__)

# From the top of the hierarchy to the bottom. A new level needs its dbt model and its name here, nothing else.
TABLES = ("slv_sessions", "slv_hits", "slv_hit_products")
GOOD = ("success", "pass")


def _run(command: str, *options: str) -> list[dict]:
    """Run dbt and return its result for every model and test."""
    with TemporaryDirectory() as folder:
        # A failed test also gives a bad exit code, so read the results instead of stopping here.
        done = subprocess.run(["dbt", "--quiet", command, "--target-path", folder, *options], check=False)
        results = Path(folder) / "run_results.json"
        if not results.exists():  # dbt itself could not run, so this says nothing about the data
            raise RuntimeError(
                f"dbt {command} could not run (exit code {done.returncode}), see its output above"
            )
        return json.loads(results.read_text())["results"]


def compile_models() -> dict[str, str]:
    """Return the final SQL of every silver model, with staging models and macros filled in."""
    # dbt also returns the tests of these models. They must not count: a new test is not a new rule.
    results = [r for r in _run("compile", "--select", "silver") if r["unique_id"].startswith("model.")]
    if not results or any(result["status"] != "success" for result in results):
        raise RuntimeError("dbt could not compile the silver models, see its output above")
    return {result["unique_id"].split(".")[-1]: result["compiled_code"] for result in results}


def build_candidates(days: list[dt.date], table: str | None = None) -> list[str]:
    """Build and test these days in silver.candidates: one table, or all of them.

    Return what went wrong; an empty list means all good.
    """
    settings = {"silver_schema": "candidates", "days": [day.isoformat() for day in days]}
    options = ["--select", table or "silver", "--vars", json.dumps(settings)]
    if table and (later := TABLES[TABLES.index(table) + 1 :]):
        # A test that compares two tables runs with the later one, because by then both are ready.
        options += ["--exclude", *later]
    results = _run("build", *options)
    if not results:
        raise RuntimeError("dbt found nothing to build")
    log_files(results)
    return [f"{r['unique_id']}: {r['message']}" for r in results if r["status"] not in GOOD]


def log_files(results: list[dict]) -> None:
    """Write one line per SQL file, so the Airflow log shows what ran, how it went and how long it took."""
    for result in results:
        kind, _, name = result["unique_id"].split(".")[:3]
        seconds = result["execution_time"]
        level = logging.INFO if result["status"] in GOOD else logging.ERROR
        log.log(level, "%-5s %-8s %5.1fs  %s", kind, result["status"], seconds, name)
