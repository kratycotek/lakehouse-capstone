"""The days this project covers: FIRST_DAY and LAST_DAY in .env (decision 17).

Bronze keeps every day that was ever loaded. Silver, gold, Power BI and the agent only have the days of this period.
"""

import argparse
import datetime as dt
import os
import sys
from dataclasses import dataclass

NAMES = ("FIRST_DAY", "LAST_DAY")


@dataclass(frozen=True)
class Period:
    first: dt.date
    last: dt.date

    def __contains__(self, day: dt.date) -> bool:
        return self.first <= day <= self.last

    def __str__(self) -> str:
        return f"{self.first} to {self.last}"


def chosen_period() -> Period:
    """Read it when it is needed, so a changed setting counts after the next start."""
    days = []
    for name in NAMES:
        try:
            days.append(dt.date.fromisoformat(os.environ[name]))
        except (KeyError, ValueError):
            raise ValueError(f"{name} in .env must be a day such as 2016-11-01") from None
    if days[0] > days[1]:
        raise ValueError(f"FIRST_DAY ({days[0]}) in .env is after LAST_DAY ({days[1]})")
    return Period(*days)


def to_backfill(period: Period, available: Period, first: dt.date | None, last: dt.date | None) -> Period:
    """The days to load: all of the period, or the part that was asked for. Refuse days that would never show."""
    asked = Period(first or period.first, last or period.last)
    if asked.first not in period or asked.last not in period or asked.first > asked.last:
        raise ValueError(
            f"{asked} is not inside the period {period}. Change FIRST_DAY and LAST_DAY in .env first"
        )
    if asked.last < available.first or asked.first > available.last:
        raise ValueError(f"Google has no data for {asked}. It has {available}")
    return Period(max(asked.first, available.first), min(asked.last, available.last))


if __name__ == "__main__":  # for scripts/backfill.sh: prints the first and last day to load
    from lakehouse.bronze.extract import available_days

    parser = argparse.ArgumentParser()
    parser.add_argument("first", type=dt.date.fromisoformat, nargs="?")
    parser.add_argument("last", type=dt.date.fromisoformat, nargs="?")
    args = parser.parse_args()
    try:
        days = to_backfill(chosen_period(), available_days(), args.first, args.last)
    except ValueError as error:
        sys.exit(str(error))
    print(days.first, days.last)
