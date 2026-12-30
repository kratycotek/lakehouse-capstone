"""Find numbers in an answer that no query returned."""

import re
from collections.abc import Iterable

from analyst.rows import Row

NUMBER = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?(?!\w|\.\d)")
ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
SMALL = 31  # days of the month, and counts such as "the top 3 channels"
YEARS = range(2000, 2100)


def numbers_in(text: str) -> list[str]:
    return [match[0].rstrip(",") for match in NUMBER.finditer(ISO_DATE.sub("", text))]


def unsupported_numbers(answer: str, rows: Iterable[Row], given: Iterable[str]) -> list[str]:
    """The numbers that match no value in the rows, not even rounded. Signs don't count: "fell by 3%"."""
    known = [abs(value) for row in rows for value in row.values() if isinstance(value, int | float)]
    known += [_value(number) for number in given]
    missing: list[str] = []
    for number in numbers_in(answer):
        value, decimals = _value(number), len(number.partition(".")[2])
        small_or_year = not decimals and (value <= SMALL or value in YEARS)
        if not small_or_year and not any(abs(round(v, decimals) - value) < 1e-9 for v in known):
            missing.append(number)
    return missing


def _value(number: str) -> float:
    return float(number.replace(",", ""))
