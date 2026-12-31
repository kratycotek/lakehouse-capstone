"""The progress of a backfill, from the runs that Airflow lists."""

import datetime as dt
import os
import subprocess
from pathlib import Path

from lakehouse.backfill import progress

FIRST, LAST = dt.date(2016, 12, 1), dt.date(2016, 12, 4)


def run(day, state, hour=1):
    return {
        "logical_date": f"2016-12-0{day}T00:00:00+00:00",
        "run_after": f"2026-12-28T0{hour}:00:00+00:00",
        "state": state,
    }


def test_the_latest_run_of_a_day_counts_and_a_missing_day_is_a_failure():
    runs = [run(1, "success"), run(2, "success", hour=3), run(2, "failed", hour=2), run(3, "running")]
    found = progress(runs, FIRST, LAST)
    assert [day.day for day in found.loaded] == [1, 2]
    assert [day.day for day in found.waiting] == [3]
    assert [day.day for day in found.failed] == [4]


def test_the_script_stops_when_it_can_not_read_the_progress(tmp_path):
    """Otherwise it would wait forever for an empty number."""
    for name, does in {"docker": 'case "$*" in *list-runs*) exit 1 ;; esac', "sleep": "exit 0"}.items():
        fake = tmp_path / name
        fake.write_text(f"#!/bin/bash\n{does}\n")
        fake.chmod(0o755)
    script = Path(__file__).parents[1] / "scripts" / "backfill.sh"
    env = os.environ | {"PATH": f"{tmp_path}:{os.environ['PATH']}"}
    done = subprocess.run(
        [script, "2016-12-01", "2016-12-02"], check=False, env=env, capture_output=True, text=True, timeout=20
    )
    assert done.returncode == 1
    assert "Stopped early" in done.stdout
