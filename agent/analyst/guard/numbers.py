"""Find numbers in an answer that nothing supports."""

import calendar
import re
from collections.abc import Iterable
from typing import NamedTuple

from analyst.rows import Row

NUMBER = re.compile(
    r"(?<![\w.])(\d[\d,]*(?:\.\d+)?)(?:\s?(k|m|bn?|thousand|million|billion)\b|(?!\w|\.\d))", re.IGNORECASE
)
TIMES = {"k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6, "b": 1e9, "bn": 1e9, "billion": 1e9}
MONTH = rf"(?:{'|'.join([*calendar.month_name[1:], *calendar.month_abbr[1:]])})\b"
DATES = re.compile(
    "|".join(
        [
            r"\d{4}-\d{2}-\d{2}",  # 2016-12-01
            rf"\b(?:\d{{1,2}}(?:,? (?:and|to) |, ))*\d{{1,2}} {MONTH}(?: 20\d{{2}}\b)?",  # 28, 29 and 30 December 2026
            rf"\b{MONTH}(?: \d{{1,2}},)? 20\d{{2}}\b",  # February 2017, February 14, 2017
            r"\b(?:in|since|during|year) 20(?:1[67]|2[67])\b",  # the years of the data, and of its versions
            r"\b\d{1,2}:\d{2}(?: \+\d{4})?",  # 15:40 +0545
        ]
    )
)
"""Dates and times as people write them. Any other "2050" is a figure. A result's own dates are shown by our code."""
ABOUT_VERSIONS = re.compile(r"\b\d+ (?:older )?(?:version|day)s?\b", re.IGNORECASE)
"""What a tool says about versions of the data, such as "held 3 days" or "5 older versions"."""
LENGTHS = re.compile(r"\b\d+ days[^.;\d]{1,30}\d+(?: days\b|(?=[.,;)]|$))")
"""Two periods, where the second often stands alone: "28 days against January's 31". But never "28 days and 31 orders"."""
VERSIONS = re.compile(r"\b(?:gold|versions?) \d+(?:(?:,|,? and|,? or| to) \d+)*\b", re.IGNORECASE)
"""The names of versions, one or several: "version 19", "versions 35, 57 and 76"."""


class Figure(NamedTuple):
    """A number as it is written: "$9.1M" is 9.1 with one decimal, times a million."""

    text: str
    shown: float
    decimals: int
    times: float

    @property
    def value(self) -> float:
        return self.shown * self.times

    def is_rounded(self, exact: float) -> bool:
        """Whether this is the exact value, rounded to the decimals it shows. Signs don't count: "fell by 3%"."""
        return abs(round(abs(exact) / self.times, self.decimals) - self.shown) < 1e-9


def figures_in(text: str) -> list[Figure]:
    return [_figure(match) for match in NUMBER.finditer(DATES.sub("", text))]


def numbers_in(text: str) -> list[str]:
    return [figure.text for figure in figures_in(text)]


def _figure(match: re.Match[str]) -> Figure:
    digits, unit = match.group(1).rstrip(","), match.group(2)
    times = TIMES[unit.lower()] if unit else 1.0
    decimals = len(digits.partition(".")[2])
    return Figure(match[0].rstrip(","), float(digits.replace(",", "")), decimals, times)


def row_counts(rows: list[Row]) -> re.Pattern[str]:
    """How an answer may mention the number of rows: "the top 10", "8 channels". Never on its own, as in "8 orders"."""
    texts = {name for row in rows for name, value in row.items() if isinstance(value, str)}
    nouns = {plural for name in texts for plural in _plurals(name.rpartition("_")[2])}
    count = len(rows)
    return re.compile(
        rf"\btop {count}\b|\b{count} (?:\w+ )?(?:{'|'.join(sorted({'rows', *nouns}))})\b", re.IGNORECASE
    )


def _plurals(noun: str) -> list[str]:
    return [f"{noun}s", f"{noun.removesuffix('y')}ies"]


def hide_numbers(text: str) -> str:
    """The text while it is still being written, before its numbers could be checked."""
    return NUMBER.sub("…", text)


def constraints(question: str, filtered_on: list[str]) -> list[str]:
    """The numbers of a question that its query really filtered on, such as "visits with more than 10 pageviews".

    A number that was only mentioned proves nothing: "wasn't revenue $250?" must not make $250 true.
    """
    used = {figure.value for value in filtered_on if NUMBER.fullmatch(value) for figure in figures_in(value)}
    # "More than 10" can be written as "at least 11".
    near = {value + step for value in used for step in (-1, 0, 1)}
    return [figure.text for figure in figures_in(question) if figure.value in near]


def unsupported_numbers(answer: str, rows: list[Row], given: Iterable[str], told: str = "") -> list[str]:
    """The numbers that match no value in the rows, not even rounded. Signs don't count: "fell by 3%".

    `told` is what the tools said about versions. Only the same words count: "3 days" doesn't support "3 orders".
    """
    names = {value for row in rows for value in row.values() if isinstance(value, str) and numbers_in(value)}
    for name in sorted(names, key=len, reverse=True):  # "22 oz Water Bottle" is a name, not a figure
        answer = answer.replace(name, "")
    named = {number for match in VERSIONS.finditer(told) for number in _digits(match[0])}
    answer = VERSIONS.sub(lambda match: "" if named.issuperset(_digits(match[0])) else match[0], answer)
    phrases = {_phrase(match[0]) for match in ABOUT_VERSIONS.finditer(told)}
    answer = LENGTHS.sub(
        lambda match: "" if phrases.issuperset(f"{n} day" for n in _digits(match[0])) else match[0], answer
    )
    answer = ABOUT_VERSIONS.sub(lambda match: "" if _phrase(match[0]) in phrases else match[0], answer)
    known = [float(value) for row in rows for value in row.values() if isinstance(value, int | float)]
    known += [figure.value for number in given for figure in figures_in(number)]
    return [figure.text for figure in figures_in(answer) if not any(map(figure.is_rounded, known))]


def _digits(text: str) -> list[str]:
    return [match[0] for match in re.finditer(r"\d+", text)]


def _phrase(text: str) -> str:
    return text.lower().removesuffix("s")
