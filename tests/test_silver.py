"""Silver's rebuild rules, tested on an in-memory DuckDB: no Docker and no dbt."""

import datetime as dt

import duckdb
import pytest

from lakehouse.silver import build, control, dbt
from lakehouse.silver.fingerprint import rules_version

DAYS = [dt.date(2016, 12, d) for d in (1, 2, 3, 4)]
SQL = "select a, 'x -- y' as b from t where a = 1"


@pytest.mark.parametrize(
    "same",
    [
        "select a, 'x -- y' as b from t where a = 1 -- note",
        "SELECT a,\n   'x -- y' AS b\nFROM t WHERE a = 1",
    ],
)
def test_comments_and_layout_keep_the_version(same):
    assert rules_version({"m": same}) == rules_version({"m": SQL})


@pytest.mark.parametrize(
    "other",
    [
        "select a, 'x -- y' as b from t where a <> 1",
        "select a, 'x -- z' as b from t where a = 1",
        "select a, 'x  -- y' as b from t where a = 1",
    ],
)
def test_logic_changes_the_version(other):
    assert rules_version({"m": other}) != rules_version({"m": SQL})


@pytest.fixture
def run(monkeypatch):
    """Silver in memory. Days listed in run.bad fail their checks."""
    con = duckdb.connect()
    con.execute("ATTACH ':memory:' AS silver")
    con.execute("CREATE SCHEMA silver.candidates")
    control.ensure_table(con)
    run = build.Run(con, dict.fromkeys(DAYS, "batch1"), "v1", "run1")
    run.bad = set()
    run.extra = ""

    def fake_dbt(days):
        for table in build.TABLES:
            values = ", ".join(f"(DATE '{day}')" for day in days)
            con.execute(
                f"CREATE OR REPLACE TABLE silver.candidates.{table} AS "
                f"SELECT session_date, '{run.version}' AS built_with {run.extra} FROM (VALUES {values}) v(session_date)"
            )
        return ["a test failed"] if run.bad & set(days) else []

    monkeypatch.setattr(build, "build_candidates", fake_dbt)
    return run


def silver(run):
    return dict(run.con.execute("SELECT session_date, built_with FROM silver.ga.slv_hits").fetchall())


def to_build(run):
    return control.days_to_build(run.batches, control.last_published(run.con), run.version)


def test_nothing_to_do_after_publishing(run):
    assert to_build(run) == (DAYS, [])
    assert build.build_days(run, DAYS) == []
    assert to_build(run) == ([], [])


def test_only_the_bad_day_is_held_back(run):
    run.bad = {DAYS[2]}
    assert build.build_days(run, DAYS) == [DAYS[2]]
    assert sorted(silver(run)) == [DAYS[0], DAYS[1], DAYS[3]]
    assert to_build(run) == ([DAYS[2]], [])  # tried again next time


def test_a_bad_day_keeps_its_previous_version(run):
    build.build_days(run, DAYS)
    run.version, run.bad = "v2", {DAYS[0]}
    build.build_days(run, DAYS)
    assert silver(run) == {DAYS[0]: "v1", DAYS[1]: "v2", DAYS[2]: "v2", DAYS[3]: "v2"}
    assert to_build(run) == ([], [DAYS[0]])


def test_new_data_or_undone_sql_causes_a_rebuild(run):
    build.build_days(run, DAYS)
    run.batches[DAYS[1]] = "batch2"
    assert to_build(run) == ([], [DAYS[1]])
    run.version = "v2"
    build.build_days(run, DAYS)
    run.version = "v1"
    assert to_build(run) == ([], DAYS)


def test_a_new_column_is_added(run):
    build.build_days(run, DAYS)
    run.version, run.extra = "v2", ", 1 AS added"
    build.build_days(run, DAYS[:1])
    rows = run.con.execute("SELECT added FROM silver.ga.slv_hits ORDER BY session_date").fetchall()
    assert rows == [(1,), (None,), (None,), (None,)]


def test_a_crash_while_publishing_changes_nothing(run, monkeypatch):
    build.build_days(run, DAYS)
    run.version = "v2"

    def crash(*args):
        raise RuntimeError("crash")

    monkeypatch.setattr(control, "record", crash)
    with pytest.raises(RuntimeError):
        build.build_days(run, DAYS)
    assert set(silver(run).values()) == {"v1"}


def test_dbt_tests_are_not_part_of_the_rules(monkeypatch):
    results = [
        {"unique_id": "model.lakehouse.slv_hits", "status": "success", "compiled_code": SQL},
        {"unique_id": "test.lakehouse.some_test", "status": "success", "compiled_code": "select 1"},
    ]
    monkeypatch.setattr(dbt, "_run", lambda *args: results)
    assert dbt.compile_models() == {"slv_hits": SQL}
