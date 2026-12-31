"""Whether an answer is right. It reads the page as a person would, and shares no rules with the agent's own check."""

import datetime as dt
import re
from typing import Literal

from pydantic import BaseModel

from analyst.rows import Row
from analyst.tools.results import KINDS
from app.contract import Answer, Table

ROSE = re.compile(r"\b(?:rose|increased|grew|up|higher|gained|more)\b", re.IGNORECASE)
FELL = re.compile(r"\b(?:fell|decreased|dropped|declined|down|lower|lost|less|fewer)\b", re.IGNORECASE)
PERIOD = re.compile(r"(\d{4}-\d{2}-\d{2}) to (\d{4}-\d{2}-\d{2})")
PER_MONTH_OR_DAY = {"month_start", "month_name", "date_day"}

ANY_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?(?:\s?(?:[kKmM]|thousand|million|billion)\b)?")
MONTH = r"(?:January|February|March|April|May|June|July|August|September|October|November|December)"
NOT_A_FIGURE = re.compile(
    "|".join(
        [
            r"\d{4}-\d{2}-\d{2}",
            rf"(?:\d{{1,2}}(?:,| and| to|, and) )*\d{{1,2}} {MONTH}(?: 20\d{{2}})?",
            rf"{MONTH} 20\d{{2}}",
            r"\b\d{1,2}:\d{2}(?: \+\d{4})?",
            r"\b(?:gold|versions?) \d+(?:(?:,| and|, and) \d+)*",
            r"\b\d+ (?:older )?versions?\b",
            r"\b\d+ days(?: \D{1,30} \d+(?=[.,;)]|$))?",
            r"\b(?:top|more than|at least|over|under|fewer than) \d+\b",
        ]
    )
)


class Also(BaseModel):
    """A second number that the answer must have."""

    sql: str
    words: list[str] = []


class Question(BaseModel):
    id: str
    kind: str
    ask: str
    expect: Literal["number", "ask", "decline"]
    sql: str = ""
    words: list[str] = []
    """With `number`, one of these must be in the answer too. With `decline`, one of them shows why."""
    also: list[Also] = []
    follows: str | None = None
    metric: str | None = None
    tables: int = 1
    """How many queries the answer must show at least."""
    days: tuple[dt.date, dt.date] | None = None
    version: Literal["oldest", "previous", "too_early"] | None = None
    """Which older version of gold a {moment} in the question stands for. The SQL runs on that version."""


def judge(question: Question, expected: list[float], answer: Answer) -> str:
    """What is wrong with the answer, or an empty string. `expected` has the number of the SQL, then those of `also`."""
    if answer.withheld:
        return "a number that no query returned (withheld)"
    said = answer.blocked or answer.text
    match question.expect:
        case "ask":
            return "" if 2 <= len(answer.choices) <= 3 and not answer.tables else "it did not ask back"
        case "decline":
            reason = _has_one(question.words, f"{said} {' '.join(answer.warnings)}")
            return "" if reason and _only_versions(answer) else "it did not decline with a reason"
        case "number":
            return (
                _wrong_number(question, expected, answer) or _wrong_source(question, answer) or _extra(answer)
            )


def _wrong_number(question: Question, expected: list[float], answer: Answer) -> str:
    if not expected or len(expected) != 1 + len(question.also):
        return "there is no expected number"
    words = [question.words, *(also.words for also in question.also)]
    said = f"{answer.text} {' '.join(answer.warnings)}"
    for number, needed in zip(expected, words, strict=True):
        places = _find(answer.text, number)
        if not places:
            return "the number is missing or wrong"
        if question.kind == "comparison" and not any(_same_way(answer.text, at, number) for at in places):
            return "it goes up where it should go down, or the other way round"
        if not _has_one(needed, said):
            return f"none of {needed} is named"
    return ""


def _wrong_source(question: Question, answer: Answer) -> str:
    """Whether the queries behind the answer are about the right metric and exactly the right days."""
    if len(answer.tables) < question.tables:
        return f"it shows {len(answer.tables)} table(s) with a source, not {question.tables}"
    used = [line.split("**")[1] for line in answer.definitions]
    if question.metric and question.metric not in used:
        return f"it rests on {used}, not on {question.metric}"
    if question.days and not any(_is_about(table, *question.days) for table in answer.tables):
        return f"no table is about {question.days[0]} to {question.days[1]}"
    return ""


def _is_about(table: Table, first: dt.date, last: dt.date) -> bool:
    """These days, or two periods that are these days together, or more days when the rows say which is which."""
    periods = [
        (dt.date.fromisoformat(match[1]), dt.date.fromisoformat(match[2]))
        for match in PERIOD.finditer(table.basis.partition("gold")[0])
    ]
    if not periods:
        return False
    whole = (min(start for start, _ in periods), max(end for _, end in periods))
    if (first, last) in [*periods, whole]:
        return True
    split = any(PER_MONTH_OR_DAY & row.keys() for row in table.rows)
    return split and whole[0] <= first and whole[1] >= last


def _extra(answer: Answer) -> str:
    extra = invented(answer)
    return f"it also shows {extra}, which its queries don't have" if extra else ""


def invented(answer: Answer) -> list[str]:
    """Figures on the page that aren't in the rows under the answer. An amount as "$9M" never is: we don't write that."""
    if answer.withheld:
        return []
    rows = [row for table in answer.tables for row in table.rows]
    text = f"{answer.text} {answer.blocked or ''}"
    for name in _names_with_digits(rows):
        text = text.replace(name, "")
    text = NOT_A_FIGURE.sub("", text)
    counts = {len(table.rows) for table in answer.tables}
    known = [abs(value) for row in rows for value in row.values() if isinstance(value, int | float)]
    return [
        number
        for number in _all(ANY_NUMBER, text)
        if not any(_equals(number, value) for value in [*known, *counts])
    ]


def _names_with_digits(rows: list[Row]) -> list[str]:
    names = {
        value for row in rows for value in row.values() if isinstance(value, str) and re.search(r"\d", value)
    }
    return sorted(names, key=len, reverse=True)


def _find(text: str, expected: float) -> list[int]:
    """Where the text has this number, rounded to the decimals it shows. The sign is judged apart."""
    text = NOT_A_FIGURE.sub(lambda match: " " * len(match[0]), text)
    return [m.start() for m in ANY_NUMBER.finditer(text) if _equals(m[0], abs(expected))]


def _equals(number: str, value: float) -> bool:
    digits = number.rstrip(",").replace(",", "")
    if not re.fullmatch(r"\d+(?:\.\d+)?", digits):
        return False
    decimals = len(digits.partition(".")[2])
    return abs(float(digits) - round(value, decimals)) < 1e-9 and (decimals > 0 or value >= 1 or value == 0)


def _same_way(text: str, at: int, expected: float) -> bool:
    """Whether the last word before the number that says up or down agrees with the sign of the expected change."""
    before = text[:at]
    if re.search(r"[-\u2212]\$?$", before):
        return expected < 0
    rose, fell = (max((m.start() for m in words.finditer(before)), default=-1) for words in (ROSE, FELL))
    return rose != fell and (rose > fell) == (expected > 0)


def _only_versions(answer: Answer) -> bool:
    """Which versions exist may be shown as the reason. Any other table is an answer after all."""
    return all(table.basis.startswith(KINDS["versions"]) for table in answer.tables)


def _has_one(words: list[str], text: str) -> bool:
    return not words or any(word.lower() in text.lower() for word in words)


def _all(pattern: re.Pattern[str], text: str) -> list[str]:
    return [match[0] for match in pattern.finditer(text)]
