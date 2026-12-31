"""How far a backfill is, for scripts/backfill.sh. It reads the output of "airflow dags list-runs -o json"."""

import argparse
import datetime as dt
import json
import sys
from typing import NamedTuple


class Progress(NamedTuple):
    loaded: list[dt.date]
    waiting: list[dt.date]
    failed: list[dt.date]
    """Also the days that never got a run."""


def progress(runs: list[dict], first: dt.date, last: dt.date) -> Progress:
    """Judge every requested day by its latest run: a day that failed and was repeated counts as loaded."""
    latest: dict[dt.date, dict] = {}
    for run in sorted(runs, key=lambda run: run["run_after"]):
        latest[dt.datetime.fromisoformat(run["logical_date"]).date()] = run
    result = Progress([], [], [])
    for n in range((last - first).days + 1):
        day = first + dt.timedelta(days=n)
        state = latest.get(day, {}).get("state")
        {"success": result.loaded, "queued": result.waiting, "running": result.waiting}.get(
            state, result.failed
        ).append(day)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("first", type=dt.date.fromisoformat)
    parser.add_argument("last", type=dt.date.fromisoformat)
    args = parser.parse_args()
    found = progress(json.load(sys.stdin), args.first, args.last)
    print(len(found.waiting), len(found.loaded), len(found.failed), *found.failed)
