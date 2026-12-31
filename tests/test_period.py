"""The chosen period: which days may be loaded, and which ones count."""

import datetime as dt

import pytest

from lakehouse.period import Period, chosen_period, to_backfill

GOOGLE = Period(dt.date(2016, 8, 1), dt.date(2017, 8, 1))
MONTHS = Period(dt.date(2016, 11, 1), dt.date(2017, 2, 28))


def test_a_wrong_setting_is_named(monkeypatch):
    assert chosen_period() == MONTHS
    monkeypatch.setenv("LAST_DAY", "28-02-2017")
    with pytest.raises(ValueError, match="LAST_DAY in .env"):
        chosen_period()
    monkeypatch.setenv("LAST_DAY", "2016-01-01")
    with pytest.raises(ValueError, match="is after"):
        chosen_period()


def test_a_backfill_loads_the_period_or_a_part_of_it():
    assert to_backfill(MONTHS, GOOGLE, None, None) == MONTHS
    part = Period(dt.date(2016, 12, 3), dt.date(2016, 12, 6))
    assert to_backfill(MONTHS, GOOGLE, part.first, part.last) == part
    with pytest.raises(ValueError, match="not inside the period"):
        to_backfill(MONTHS, GOOGLE, dt.date(2016, 9, 1), dt.date(2016, 9, 30))


def test_a_period_that_google_does_not_have_is_refused_or_cut():
    with pytest.raises(
        ValueError, match="Google has no data for 2015-01-01 to 2015-09-01. It has 2016-08-01 to 2017-08-01"
    ):
        to_backfill(Period(dt.date(2015, 1, 1), dt.date(2015, 9, 1)), GOOGLE, None, None)
    wide = Period(dt.date(2016, 1, 1), dt.date(2016, 9, 30))
    assert to_backfill(wide, GOOGLE, None, None) == Period(dt.date(2016, 8, 1), dt.date(2016, 9, 30))
