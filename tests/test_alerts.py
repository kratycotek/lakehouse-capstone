from types import SimpleNamespace

from lakehouse.alerts import log_failure

TI = SimpleNamespace(dag_id="ingest_ga", task_id="load", try_number=4)


def test_message_names_the_task_the_day_and_the_reason(caplog):
    log_failure({"ti": TI, "ds": "2016-12-01", "exception": RuntimeError("row counts differ")})
    for part in ("ingest_ga.load", "2016-12-01", "4 attempt(s)", "row counts differ"):
        assert part in caplog.text


def test_works_for_runs_without_a_day(caplog):
    log_failure({"ti": TI, "exception": RuntimeError("x")})
    assert "day none" in caplog.text
