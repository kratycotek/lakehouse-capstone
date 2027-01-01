"""Gold's publishing rules, tested on an in-memory DuckDB: no Docker and no dbt."""

import datetime as dt

import duckdb
import pytest

from lakehouse import control, dbt
from lakehouse.gold import build

DAYS = [dt.date(2016, 12, d) for d in (1, 2, 3)]
TABLES = (*build.DIMENSIONS, *build.FACTS, *build.DAILY)


@pytest.fixture
def lake(monkeypatch):
    """Silver and gold in memory, with three published silver days."""
    con = duckdb.connect()
    for layer in ("silver", "gold"):
        con.execute(f"ATTACH ':memory:' AS {layer}")
        control.ensure_table(con, layer)
    for day in DAYS:
        control.record(con, "silver", day, ("batch1", "s1"), "published", 1, "run1")
    monkeypatch.setattr(build, "connect", lambda: con)
    set_sql(monkeypatch, "select 1 as a")
    return con


def set_sql(monkeypatch, sql):
    monkeypatch.setattr(dbt, "compile_models", lambda layer: dict.fromkeys(TABLES, sql))


def build_candidates(con, plan, label):
    """Do what dbt does: dimensions without days, the other tables with only the days in the plan."""
    days = ", ".join(f"(DATE '{day}')" for day in plan["versions"])
    for table in TABLES:
        source = "(SELECT 1)" if table in build.DIMENSIONS else f"(VALUES {days}) AS v (session_date)"
        con.execute(
            f"CREATE OR REPLACE TABLE gold.candidates.{table} AS SELECT *, '{label}' AS built FROM {source}"
        )
        control.log_build(con, "gold", table, plan["run_id"])


def publish_all(con, label="v1"):
    plan = build.find_days(f"run {label}")
    build_candidates(con, plan, label)
    build.publish(plan)
    return plan


def shown(con, table):
    return dict(con.execute(f"SELECT session_date, built FROM gold.ga.{table}").fetchall())


def test_first_run_builds_every_day_and_then_stops(lake):
    plan = publish_all(lake)
    assert (list(plan["versions"]), plan["all_days"]) == ([str(day) for day in DAYS], True)
    assert build.find_days("run2") is None


def test_a_changed_silver_day_replaces_only_that_day(lake):
    publish_all(lake)
    control.record(lake, "silver", DAYS[1], ("batch2", "s1"), "published", 1, "run2")
    plan = publish_all(lake, "v2")
    assert (list(plan["versions"]), plan["all_days"]) == ([str(DAYS[1])], False)
    for table in (*build.FACTS, *build.DAILY):
        assert shown(lake, table) == {DAYS[0]: "v1", DAYS[1]: "v2", DAYS[2]: "v1"}
    assert lake.execute("SELECT built FROM gold.ga.dim_visitor").fetchall() == [("v2",)]


def test_an_old_run_can_not_publish_the_tables_of_a_newer_one(lake):
    old = publish_all(lake)
    control.record(lake, "silver", DAYS[1], ("batch2", "s1"), "published", 1, "run2")
    publish_all(lake, "v2")
    with pytest.raises(RuntimeError, match="run v1 did not build"):
        build.publish(old)
    assert shown(lake, "fct_sessions") == {DAYS[0]: "v1", DAYS[1]: "v2", DAYS[2]: "v1"}


def test_an_old_run_can_not_publish_what_a_failed_newer_one_left_behind(lake, monkeypatch):
    old = publish_all(lake)
    control.record(lake, "silver", DAYS[1], ("batch2", "s1"), "published", 1, "run2")
    newer = build.find_days("run2")

    def replaces_the_table_and_fails(*_):
        lake.execute("CREATE OR REPLACE TABLE gold.candidates.fct_sessions AS SELECT 'bad' AS built")
        return ["a test failed"]

    monkeypatch.setattr(dbt, "problems", replaces_the_table_and_fails)
    with pytest.raises(RuntimeError, match="a test failed"):
        build.build_table(newer, "fct_sessions")
    with pytest.raises(RuntimeError, match="run v1 did not build"):
        build.publish(old)


def test_clearing_the_control_table_rebuilds_every_day(lake):
    """What the runbook says under "Rebuild everything"."""
    publish_all(lake)
    lake.execute("DELETE FROM gold.ga.load_control")
    assert build.find_days("run2")["all_days"]


def test_changed_gold_sql_rebuilds_every_day(lake, monkeypatch):
    publish_all(lake)
    set_sql(monkeypatch, "select 1 as a -- only a comment")
    assert build.find_days("run2") is None
    set_sql(monkeypatch, "select 2 as a")
    assert build.find_days("run2")["all_days"]


def test_a_failed_silver_day_is_not_new_work(lake):
    publish_all(lake)
    control.record(lake, "silver", DAYS[0], ("batch2", "s1"), "failed", None, "run2")
    assert build.find_days("run2") is None


def test_a_crash_while_publishing_changes_nothing(lake, monkeypatch):
    publish_all(lake)
    control.record(lake, "silver", DAYS[1], ("batch2", "s1"), "published", 1, "run2")
    plan = build.find_days("run2")
    build_candidates(lake, plan, "v2")

    def crash(*args):
        raise RuntimeError("crash")

    monkeypatch.setattr(control, "record", crash)
    with pytest.raises(RuntimeError, match="crash"):
        build.publish(plan)
    assert set(shown(lake, "agg_product_daily").values()) == {"v1"}
    assert lake.execute("SELECT built FROM gold.ga.dim_visitor").fetchall() == [("v1",)]


@pytest.mark.parametrize(("status", "fails"), [("pass", False), ("warn", False), ("fail", True)])
def test_a_failed_check_stops_gold_but_a_warning_does_not(monkeypatch, status, fails):
    result = {"unique_id": "test.lakehouse.t.1", "status": status, "message": "m", "execution_time": 0.1}
    monkeypatch.setattr(dbt, "run", lambda *args: [result])
    plan = {"run_id": "run1", "versions": {"2016-12-01": ["batch1", "s1-g1"]}, "all_days": True}
    if fails:
        with pytest.raises(RuntimeError, match="Gold keeps its previous version"):
            build.check(plan)
    else:
        build.check(plan)


def test_a_model_without_a_name_in_the_code_is_an_error(lake, monkeypatch):
    monkeypatch.setattr(dbt, "compile_models", lambda layer: {"dim_new": "select 1"})
    with pytest.raises(RuntimeError, match="dim_new"):
        build.find_days("run1")


def test_a_changed_period_replaces_all_days_at_once(lake):
    """Silver has dropped 1 December, because the period now starts on the 2nd."""
    publish_all(lake)
    control.record(lake, "silver", DAYS[0], ("batch1", "s1"), "removed", 0, "run2")
    plan = publish_all(lake, "v2")
    assert (list(plan["versions"]), plan["all_days"]) == ([str(day) for day in DAYS[1:]], True)
    for table in (*build.FACTS, *build.DAILY):
        assert shown(lake, table) == {DAYS[1]: "v2", DAYS[2]: "v2"}
    assert build.find_days("run3") is None
    control.record(lake, "silver", DAYS[0], ("batch1", "s1"), "published", 1, "run4")
    assert list(build.find_days("run4")["versions"]) == [str(DAYS[0])]  # and back again
