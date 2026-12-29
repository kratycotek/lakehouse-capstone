import datetime as dt

import pytest

from analyst.semantic.periods import relative_periods, within
from analyst.semantic.request import BadRequest, Period


def days(start: str, end: str) -> Period:
    return Period(start=dt.date.fromisoformat(start), end=dt.date.fromisoformat(end))


LOADED = days("2016-11-01", "2017-02-28")


def test_last_month_is_the_last_complete_month_with_data():
    assert relative_periods(LOADED)["last month"] == days("2017-02-01", "2017-02-28")
    assert relative_periods(LOADED)["the month before"] == days("2017-01-01", "2017-01-31")
    assert relative_periods(LOADED)["last week"] == days("2017-02-20", "2017-02-26")
    half_loaded = days("2016-11-01", "2017-02-10")
    assert relative_periods(half_loaded)["last month"] == days("2017-01-01", "2017-01-31")
    assert "last month" not in relative_periods(days("2017-02-10", "2017-02-20"))


@pytest.mark.parametrize(
    ("asked", "answer"),
    [
        (days("2026-12-01", "2026-12-31"), "Did you mean December 2016?"),
        (days("2024-02-01", "2024-02-29"), "Did you mean February 2017?"),
        (days("2025-12-20", "2026-01-05"), "Did you mean 2016-12-20 to 2017-01-05?"),
        (days("2026-07-01", "2026-07-31"), "The data covers 2016-11-01 to 2017-02-28."),
    ],
)
def test_dates_without_data_are_refused_with_a_suggestion(asked: Period, answer: str):
    with pytest.raises(BadRequest) as refused:
        _ = within(asked, LOADED)
    assert str(refused.value) == f"That date does not exist in the data range. {answer}"


def test_keeps_only_the_days_with_data():
    assert within(days("2017-02-01", "2017-03-31"), LOADED) == days("2017-02-01", "2017-02-28")
