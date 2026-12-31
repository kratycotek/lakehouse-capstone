"""Dates, for data that stops long before today."""

import datetime as dt

from analyst.semantic.request import BadRequest, Period

DAY = dt.timedelta(days=1)
ONLY_LOADED = "Part of the period has no data; this covers only the days that do"


def relative_periods(loaded: Period) -> dict[str, Period]:
    """What "last month" means: count back from the last loaded day, in complete months and weeks.

    Periods that start before the first loaded day are left out, because half a month looks like a bad month.
    """
    month_ended = (loaded.end + DAY).day == 1
    month = _month_until(loaded.end if month_ended else loaded.end.replace(day=1) - DAY)
    sunday = loaded.end - DAY * (loaded.end.isoweekday() % 7)
    periods = {
        "last day": Period(start=loaded.end, end=loaded.end),
        "last week": Period(start=sunday - 6 * DAY, end=sunday),
        "the week before": Period(start=sunday - 13 * DAY, end=sunday - 7 * DAY),
        "last month": month,
        "the month before": _month_until(month.start - DAY),
        "all loaded days": loaded,
    }
    return {name: period for name, period in periods.items() if period.start >= loaded.start}


def within(asked: Period, loaded: Period) -> Period:
    """The part of a period that has data. A period without any is refused, not answered with 0."""
    if asked.end < loaded.start or asked.start > loaded.end:
        meant = _same_days_in_another_year(asked, loaded)
        hint = f"Did you mean {_name(meant)}?" if meant else f"The data covers {loaded}."
        raise BadRequest(f"That date does not exist in the data range. {hint}")
    return Period(start=max(asked.start, loaded.start), end=min(asked.end, loaded.end))


def _month_until(last_day: dt.date) -> Period:
    return Period(start=last_day.replace(day=1), end=last_day)


def _same_days_in_another_year(asked: Period, loaded: Period) -> Period | None:
    """The latest year in which the asked days have data."""
    for year in range(loaded.end.year, loaded.start.year - 1, -1):
        start = _in_year(asked.start, year)
        end = _in_year(asked.end, year + asked.end.year - asked.start.year)
        if start >= loaded.start and end <= loaded.end:
            return Period(start=start, end=end)
    return None


def _in_year(day: dt.date, year: int) -> dt.date:
    """The same day in another year; the last day of February stays the last day."""
    if (day.month, (day + DAY).day) == (2, 1):
        return dt.date(year, 3, 1) - DAY
    return day.replace(year=year)


def _name(period: Period) -> str:
    whole_month = period.start.day == 1 and (period.end + DAY).day == 1 and period.days <= 31
    return f"{period.start:%B %Y}" if whole_month else str(period)
