"""The checks before anything reaches Power BI, tested without Docker, BigQuery or PostgreSQL."""

import copy
import datetime as dt
from decimal import Decimal

import duckdb
import pytest

from lakehouse import semantic
from lakehouse.serving.reconcile import compare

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
