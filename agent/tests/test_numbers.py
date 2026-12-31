import pytest

from analyst.guard.numbers import constraints, row_counts, unsupported_numbers
from analyst.rows import Row

ROWS: list[Row] = [
    {
        "channel": "Referral",
        "revenue": 223509.44,
        "conversion_rate_pct": 4.92,
        "change_pct": -3.5,
        "orders": 1761,
    }
]


@pytest.mark.parametrize(
    ("answer", "missing"),
    [
        ("Referral earned $223,509.44 from 1 Nov 2016 to 28 Feb 2017.", []),
        ("It converted 4.9% and fell by 3.5%.", []),
        ("Referral earned $223,510, with 1,761 orders.", ["223,510"]),
        ("That is 57% of the total.", ["57"]),
        ("There were 17 orders.", ["17"]),  # small numbers can be invented too
        ("There were 2,017 orders in February 2017.", ["2,017"]),
        ("From 1 to 14 February 2017 it earned $223,509.44.", []),
        ("Written on 28, 29 and 30 December 2026.", []),
        ("There were 29 orders, and 30 in December.", ["29", "30"]),
        ("Covers 2016-11-01 to 2017-02-28.", []),
        ("You asked about more than 250 pageviews.", []),
        ("We had 2050 orders.", ["2050"]),
        ("A total of 2017 orders.", ["2017"]),
        ("Revenue was $9M.", ["9M"]),
        ("Revenue was about $0.2 million.", []),
        ("Revenue was $224k.", []),  # 223,509.44, rounded
        ("Revenue was $225k.", ["225k"]),
        ("On February 14, 2017 and since 2016.", []),
    ],
)
def test_finds_numbers_that_no_query_returned(answer: str, missing: list[str]):
    assert unsupported_numbers(answer, ROWS, given=["250"]) == missing


def test_a_number_of_the_question_counts_only_if_the_query_filtered_on_it():
    question = "How many visits had more than 10 pageviews? Wasn't revenue $250?"
    assert constraints(question, []) == []
    assert constraints(question, ["10"]) == ["10"]
    assert constraints(question, ["11"]) == ["10"]  # "at least 11" says the same
    assert constraints("Revenue of the 22 oz Bottle?", ["22 oz Bottle"]) == []


def test_facts_about_versions_need_the_same_words():
    told = "- gold version 19, written 2026-12-28 15:28 +0545, not checked against BigQuery, with 3 days"
    answer = "Version 19, written on 28 December 2026 at 15:28, held 3 days."
    assert unsupported_numbers(answer, [], [], told) == []
    assert unsupported_numbers("There were 3 orders and 19 visits.", [], [], told) == ["3", "19"]
    assert unsupported_numbers("It held 4 days.", [], [], told) == ["4"]


def test_a_number_in_a_product_name_is_no_figure():
    rows: list[Row] = [{"product_name": "22 oz Water Bottle", "units_sold": 1310}]
    assert unsupported_numbers("The 22 oz Water Bottle sold 1,310 units.", rows, []) == []
    assert unsupported_numbers("22 bottles were sold.", rows, []) == ["22"]


def test_several_versions_can_be_named_together():
    told = "Versions of gold: version 35, version 57, version 76; gold 111. There are 5 older versions."
    assert (
        unsupported_numbers(
            "Versions 35, 57 and 76 match gold 111. The 5 older versions do too.", [], [], told
        )
        == []
    )
    assert unsupported_numbers("Versions 35 and 58 match.", [], [], told) == ["35", "58"]
    assert unsupported_numbers("There were 57 orders.", [], [], told) == ["57"]


@pytest.mark.parametrize(
    ("answer", "missing"),
    [
        ("February had 28 days against January's 31.", []),
        ("February had 28 days instead of 31, so less was sold.", []),
        ("February had 28 days against 30.", ["30"]),
        ("There were 28 orders against 31.", ["28", "31"]),
        ("February has 28 days and January has 31.", []),
        ("In 28 days we had 31 orders.", ["31"]),
    ],
)
def test_the_length_of_a_period_is_known(answer: str, missing: list[str]):
    assert unsupported_numbers(answer, [], [], told="28 days\n31 days") == missing


def test_the_number_of_rows_is_only_known_as_that():
    rows: list[Row] = [{"channel": name, "revenue": 1.5} for name in ("Direct", "Referral", "Social")]
    for right in ("All 3 channels grew.", "These are the top 3.", "The 3 largest channels."):
        assert unsupported_numbers(row_counts(rows).sub("", right), rows, []) == []
    assert unsupported_numbers(row_counts(rows).sub("", "There were 3 orders."), rows, []) == ["3"]
