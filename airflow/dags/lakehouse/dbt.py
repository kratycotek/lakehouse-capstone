"""Run dbt for silver and gold. Each command is its own process, so its memory is freed afterwards."""

import json
import logging
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

log = logging.getLogger(__name__)

LEVELS = {"success": logging.INFO, "pass": logging.INFO, "warn": logging.WARNING}  # anything else is an error


def run(command: str, *options: str) -> list[dict]:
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


def compile_models(layer: str) -> dict[str, str]:
    """Return the final SQL of every model in this layer, with staging models and macros filled in."""
    # dbt also returns the tests of these models. They must not count: a new test is not a new rule.
    results = [r for r in run("compile", "--select", layer) if r["unique_id"].startswith("model.")]
    if not results or any(result["status"] != "success" for result in results):
        raise RuntimeError(f"dbt could not compile the {layer} models, see its output above")
    return {result["unique_id"].split(".")[-1]: result["compiled_code"] for result in results}


def problems(command: str, *options: str) -> list[str]:
    """Run dbt, log every SQL file and return what went wrong; an empty list means all good."""
    results = run(command, *options)
    if not results:
        raise RuntimeError(f"dbt {command} found nothing to do")
    log_files(results)
    return [f"{r['unique_id']}: {r['message']}" for r in results if r["status"] not in LEVELS]


def log_files(results: list[dict]) -> None:
    """Write one line per SQL file, so the Airflow log shows what ran, how it went and how long it took."""
    for result in results:
        kind, _, name = result["unique_id"].split(".")[:3]
        seconds = result["execution_time"]
        level = LEVELS.get(result["status"], logging.ERROR)
        log.log(level, "%-5s %-8s %5.1fs  %s", kind, result["status"], seconds, name)
