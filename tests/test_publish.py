"""The checks before anything reaches Power BI, tested without Docker, BigQuery or PostgreSQL."""

import copy
import datetime as dt
from decimal import Decimal
from importlib import import_module

import duckdb
import pytest

from lakehouse import semantic
from lakehouse.serving.reconcile import compare

# The package offers the functions under the names of their modules, so the modules are looked up by name.
publish, reconcile = (import_module(f"lakehouse.serving.{name}") for name in ("publish", "reconcile"))
DAY1, DAY2 = dt.date(2016, 12, 1), dt.date(2016, 12, 2)
GOOGLE = {DAY1: (4200, 51, Decimal("5418.21")), DAY2: (3751, 43, Decimal("5443.07"))}
TYPES = {
    "String": "VARCHAR",
    "Integer": "BIGINT",
    "Decimal": "DECIMAL(12, 2)",
    "Boolean": "BOOLEAN",
    "Date": "DATE",
}


def differences(gold):
    return {(day, metric): diff for day, metric, _, _, diff in compare(GOOGLE, gold) if diff}


def test_equal_totals_have_no_differences():
    assert len(compare(GOOGLE, dict(GOOGLE))) == 6  # 2 days x 3 metrics
    assert differences(dict(GOOGLE)) == {}


def test_revenue_on_the_wrong_day_is_found_although_the_total_is_right():
    gold = {DAY1: (4200, 51, Decimal("5518.21")), DAY2: (3751, 43, Decimal("5343.07"))}
    assert differences(gold) == {(DAY1, "revenue"): 100, (DAY2, "revenue"): -100}


def test_a_day_missing_in_gold_is_found():
    assert differences({DAY1: GOOGLE[DAY1]})[(DAY2, "sessions")] == -3751


@pytest.fixture
def lakehouse(monkeypatch):
    """Google has 1 to 5 December. Set the days that bronze and gold have, and get what reconcile asked and compared."""
    google = {dt.date(2016, 12, n): (100 * n, n, Decimal(n)) for n in range(1, 6)}
    state = {"loaded": set(google), "asked": None}
    monkeypatch.setenv("FIRST_DAY", "2016-12-01")
    monkeypatch.setenv("LAST_DAY", "2016-12-05")

    def google_totals(first, last):
        state["asked"] = (first, last)
        return {day: totals for day, totals in google.items() if first <= day <= last}

    monkeypatch.setattr(reconcile, "connect", lambda: FakeVersion())
    monkeypatch.setattr(reconcile, "attach_gold_at", lambda con, version: None)
    monkeypatch.setattr(reconcile, "gold_totals", lambda con: {day: google[day] for day in state["loaded"]})
    monkeypatch.setattr(reconcile, "google_totals", google_totals)
    monkeypatch.setattr(reconcile, "store", lambda con, rows: None)
    monkeypatch.setattr(
        reconcile.control, "bronze_batches", lambda con: dict.fromkeys(state["loaded"], "batch1")
    )
    monkeypatch.setattr(
        reconcile.control,
        "last_published",
        lambda con, layer: dict.fromkeys(state["loaded"], ("batch1", "rules")),
    )
    return state


def test_a_complete_period_is_published(lakehouse):
    assert reconcile.reconcile() == 7


def test_the_newest_day_is_as_far_as_it_checks(lakehouse, caplog):
    """Loading day by day: 4 and 5 December are not there yet, and that is no reason to hold back the others."""
    lakehouse["loaded"] = {dt.date(2016, 12, n) for n in (1, 2, 3)}
    assert reconcile.reconcile() == 7
    assert lakehouse["asked"] == (dt.date(2016, 12, 1), dt.date(2016, 12, 3))
    assert "Loaded until 2016-12-03. The period goes on until 2016-12-05" in caplog.text


@pytest.mark.parametrize("missing", [1, 3])
def test_a_day_that_was_never_loaded_stops_it(lakehouse, missing):
    """Nobody loaded it, so nothing of ours knows about it. Google does."""
    lakehouse["loaded"].remove(dt.date(2016, 12, missing))
    with pytest.raises(RuntimeError, match=f"2016-12-0{missing} sessions: Google {missing}00, gold 0"):
        reconcile.reconcile()


def test_without_any_day_it_says_so(lakehouse):
    lakehouse["loaded"] = set()
    with pytest.raises(RuntimeError, match="No day of the period 2016-12-01 to 2016-12-05 is loaded yet"):
        reconcile.reconcile()


def test_an_older_load_is_found_even_if_all_totals_are_equal():
    loaded, published = (
        {DAY1: "batch1", DAY2: "batch1"},
        {DAY1: ("batch1", "rules"), DAY2: ("batch1", "rules")},
    )
    assert reconcile.late_days(loaded, published) == []
    assert reconcile.late_days({**loaded, DAY1: "batch2"}, published) == [str(DAY1)]


class FakeVersion:
    """A connection that only knows the newest version of gold."""

    def execute(self, sql):
        return self

    def fetchone(self):
        return (7,)


def test_an_ossie_file_that_changed_after_the_check_is_not_published():
    with pytest.raises(RuntimeError, match="changed after it was checked"):
        publish.copy(7, "digest of another file")


@pytest.fixture
def model():
    return copy.deepcopy(semantic.load_model())


@pytest.fixture
def gold(model):
    """Empty tables with the columns that the real Ossie file names."""
    con = duckdb.connect()
    con.execute("ATTACH ':memory:' AS gold")
    con.execute("CREATE SCHEMA gold.ga")
    for dataset in model["datasets"]:
        columns = ", ".join(f"{f['expression']['sql']} {TYPES[f['datatype']]}" for f in dataset["fields"])
        con.execute(f"CREATE TABLE gold.{dataset['source']} ({columns})")
    return con


def test_our_ossie_file_is_valid(gold, model):
    assert semantic.find_problems(gold, model, "gold") == []


def test_a_column_renamed_in_gold_is_found(gold, model):
    gold.execute("ALTER TABLE gold.ga.dim_channel RENAME COLUMN channel TO channel_name")
    (problem,) = semantic.find_problems(gold, model, "gold")
    assert problem.startswith("dim_channel") and '"channel"' in problem


def test_a_field_with_another_type_than_in_gold_is_found(gold, model):
    gold.execute("ALTER TABLE gold.ga.dim_device ALTER device_key TYPE VARCHAR")
    problems = semantic.find_problems(gold, model, "gold")
    assert problems == ["dim_device.device_key: gold has VARCHAR, Ossie says Integer"]


def test_a_metric_with_an_unknown_field_is_found(gold, model):
    model["metrics"][0]["expression"]["sql"] = "SUM(fct_sessions.nothing)"
    (problem,) = semantic.find_problems(gold, model, "gold")
    assert problem.startswith("sessions")


def test_a_relationship_with_an_unknown_field_is_found(gold, model):
    model["relationships"][0]["to_columns"] = ["day"]
    assert semantic.find_problems(gold, model, "gold") == ["sessions_to_date: dim_date has no field ['day']"]


def test_an_invalid_file_is_found(gold, model):
    model["datasets"][0]["fields"][0]["datatype"] = "Text"
    (problem,) = semantic.find_problems(gold, model, "gold")
    assert "'Text' is not one of" in problem
