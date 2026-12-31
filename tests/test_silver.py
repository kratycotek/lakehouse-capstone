"""Silver's rebuild rules, tested on an in-memory DuckDB: no Docker and no dbt."""

import datetime as dt

import duckdb
import pytest

from lakehouse import control, dbt
from lakehouse.fingerprint import rules_version
from lakehouse.period import Period
from lakehouse.silver import build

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
    control.ensure_build_log(con, "silver")
    control.ensure_table(con, "silver")
    run = build.Run(con, dict.fromkeys(DAYS, "batch1"), "v1", "run1")
    run.bad = set()
    run.extra = ""

    def fake_dbt(days):
        for table in build.TABLES:
            values = ", ".join(f"(DATE '{day}', '{run.batches[day]}')" for day in days)
            con.execute(
                f"CREATE OR REPLACE TABLE silver.candidates.{table} AS "
                f"SELECT session_date, bronze_batch_id, '{run.version}' AS built_with {run.extra} "
                f"FROM (VALUES {values}) v(session_date, bronze_batch_id)"
            )
        return ["a test failed"] if run.bad & set(days) else []

    monkeypatch.setattr(build, "build_candidates", fake_dbt)
    return run


def silver(run):
    return dict(run.con.execute("SELECT session_date, built_with FROM silver.ga.slv_hits").fetchall())


def to_build(run):
    wanted = {day: (batch, run.version) for day, batch in run.batches.items()}
    return control.days_to_build(wanted, control.last_published(run.con, "silver"))


def test_nothing_to_do_after_publishing(run):
    assert to_build(run) == (DAYS, [])
    build.publish_good_days(run, DAYS)
    assert run.failed == []
    assert to_build(run) == ([], [])


def test_only_the_bad_day_is_held_back(run):
    run.bad = {DAYS[2]}
    build.publish_good_days(run, DAYS)
    assert run.failed == [DAYS[2]]
    assert sorted(silver(run)) == [DAYS[0], DAYS[1], DAYS[3]]
    assert to_build(run) == ([DAYS[2]], [])  # tried again next time


def test_a_bad_day_keeps_its_previous_version(run):
    build.publish_good_days(run, DAYS)
    run.version, run.bad = "v2", {DAYS[0]}
    build.publish_good_days(run, DAYS)
    assert silver(run) == {DAYS[0]: "v1", DAYS[1]: "v2", DAYS[2]: "v2", DAYS[3]: "v2"}
    assert to_build(run) == ([], [DAYS[0]])


def test_new_data_or_undone_sql_causes_a_rebuild(run):
    build.publish_good_days(run, DAYS)
    run.batches[DAYS[1]] = "batch2"
    assert to_build(run) == ([], [DAYS[1]])
    run.version = "v2"
    build.publish_good_days(run, DAYS)
    run.version = "v1"
    assert to_build(run) == ([], DAYS)


def test_a_new_column_is_added(run):
    build.publish_good_days(run, DAYS)
    run.version, run.extra = "v2", ", 1 AS added"
    build.publish_good_days(run, DAYS[:1])
    rows = run.con.execute("SELECT added FROM silver.ga.slv_hits ORDER BY session_date").fetchall()
    assert rows == [(1,), (None,), (None,), (None,)]


def key_type(run):
    return run.con.execute("SELECT typeof(key) FROM silver.ga.slv_hits LIMIT 1").fetchone()[0]


def test_a_new_column_type_replaces_the_whole_table(run):
    run.extra = ", 'a1' AS key"
    build.publish_good_days(run, DAYS)
    run.version, run.extra = "v2", ", 1::BIGINT AS key"
    build.publish_good_days(run, DAYS)
    assert key_type(run) == "BIGINT"
    assert set(silver(run).values()) == {"v2"}


def test_a_new_column_type_is_refused_if_a_day_is_missing(run):
    run.extra = ", 'a1' AS key"
    build.publish_good_days(run, DAYS)
    run.version, run.extra = "v2", ", 1::BIGINT AS key"
    with pytest.raises(RuntimeError, match="new type"):
        build.publish_good_days(run, DAYS[:2])
    assert key_type(run) == "VARCHAR"
    assert silver(run) == dict.fromkeys(DAYS, "v1")


def test_a_crash_while_publishing_changes_nothing(run, monkeypatch):
    build.publish_good_days(run, DAYS)
    run.version = "v2"

    def crash(*args):
        raise RuntimeError("crash")

    monkeypatch.setattr(control, "record", crash)
    with pytest.raises(RuntimeError):
        build.publish_good_days(run, DAYS)
    assert set(silver(run).values()) == {"v1"}


def test_dbt_tests_are_not_part_of_the_rules(monkeypatch):
    results = [
        {"unique_id": "model.lakehouse.slv_hits", "status": "success", "compiled_code": SQL},
        {"unique_id": "test.lakehouse.some_test", "status": "success", "compiled_code": "select 1"},
    ]
    monkeypatch.setattr(dbt, "run", lambda *args: results)
    assert dbt.compile_models("silver") == {"slv_hits": SQL}


def test_stops_when_the_sql_looks_wrong(run):
    run.bad = set(DAYS)
    with pytest.raises(RuntimeError, match="mistake in the SQL"):
        build.publish_good_days(run, DAYS)
    assert len(run.failed) == build.MAX_BAD_DAYS


@pytest.mark.parametrize(
    ("table", "later"),
    [
        ("slv_sessions", ("slv_hits", "slv_hit_products")),
        ("slv_hits", ("slv_hit_products",)),
        ("slv_hit_products", ()),
    ],
)
def test_a_table_skips_tests_that_need_a_later_table(monkeypatch, table, later):
    calls = []
    done = {
        "unique_id": f"model.lakehouse.{table}",
        "status": "success",
        "message": "OK",
        "execution_time": 0.1,
    }
    monkeypatch.setattr(dbt, "run", lambda *args: calls.append(args) or [done])
    assert build.build_candidates(DAYS, table) == []
    options = calls[0]
    assert options[options.index("--exclude") + 1 : options.index("--vars")] == ("gold", *later)


def test_the_warning_is_logged_when_it_stops_early(run, monkeypatch, caplog):
    build.publish_good_days(run, DAYS)
    monkeypatch.setattr(build, "connect", lambda: run.con)
    run.bad = set(DAYS)
    plan = {"run_id": "run2", "version": "v2", "batches": {str(day): "batch1" for day in DAYS}}
    with pytest.raises(RuntimeError, match="mistake in the SQL"):
        build.publish_days(plan, all_tables_passed=False)
    assert caplog.text.count("still shows its previous version") == build.MAX_BAD_DAYS


def test_a_changed_period_removes_the_days_outside_it_and_can_be_undone(run):
    build.publish_good_days(run, DAYS)
    from_the_second = Period(DAYS[1], DAYS[-1])
    build.remove_days_outside(run.con, from_the_second, "run2")
    assert sorted(silver(run)) == DAYS[1:]
    assert control.last_published(run.con, "silver").keys() == set(DAYS[1:])
    build.remove_days_outside(run.con, from_the_second, "run3")  # nothing left to remove
    assert to_build(run) == ([DAYS[0]], [])  # back in the period: built again, without a new download


def test_a_crash_while_removing_days_changes_nothing(run, monkeypatch):
    build.publish_good_days(run, DAYS)

    def crash(*_):
        raise RuntimeError("stopped")

    monkeypatch.setattr(control, "record", crash)
    with pytest.raises(RuntimeError, match="stopped"):
        build.remove_days_outside(run.con, Period(DAYS[1], DAYS[-1]), "run2")
    assert sorted(silver(run)) == DAYS


def test_a_day_outside_the_period_in_bronze_is_ignored():
    """One day of an earlier year must not look like the start of a very long gap."""
    con = duckdb.connect()
    con.execute("ATTACH ':memory:' AS bronze")
    con.execute("CREATE SCHEMA bronze.ga")
    con.execute(
        "CREATE TABLE bronze.ga.sessions AS SELECT * FROM (VALUES (DATE '2015-12-31', 'a'), ('2016-12-01', 'b')) v(date, _batch_id)"
    )
    assert control.bronze_batches(con) == {dt.date(2016, 12, 1): "b"}
