"""Ask the real agent every question of questions.yaml, and compare its answers with SQL written by hand.

    uv run python -m evals.run             all questions; writes evals/report.md
    uv run python -m evals.run follow-2    one question, with those it follows

It needs the database and a Claude login, and costs about a dollar. Settings are those of the agent (analyst/context.py).
"""

import asyncio
import datetime as dt
import sys
import tempfile
import uuid
from pathlib import Path
from typing import NamedTuple

import yaml
from pydantic import TypeAdapter

from analyst.catalog import Catalog, read_catalog
from analyst.context import Context, Settings
from analyst.lake import Version
from analyst.rows import QueryError
from analyst.run_agent import run_agent
from analyst.semantic.request import BadRequest
from app.contract import Answer
from evals.judge import Question, invented, judge

FOLDER = Path(__file__).parent
TARGET = 0.85
USER = "evaluation"


ONE_NUMBER = TypeAdapter(tuple[float])
NOT_ASKED = "not asked: fewer than two versions of the data are kept"
QUESTIONS = TypeAdapter(list[Question])


class Outcome(NamedTuple):
    question: Question
    expected: list[float]
    answer: Answer
    problem: str
    """Empty when the answer is right."""


class Asked(NamedTuple):
    question: Question
    version: Version | None


async def _with_moment(question: Question, context: Context, catalog: Catalog) -> Asked | None:
    """Fill in the {moment}, or None if there is no such version. A new lakehouse has only one."""
    if question.version is None:
        return Asked(question, None)
    try:
        versions = (await context.lake.history(catalog.model, catalog.release.gold_version)).versions
        filled: list[Version] = []
        for version in versions:
            try:
                _ = await context.lake.held(version.number, catalog.model)
            except BadRequest:  # the tables were there, but without a row
                continue
            filled.append(version)
    except (BadRequest, QueryError):
        return None
    if len(filled) < 2:
        return None
    version = filled[1] if question.version == "previous" else filled[-1]
    early = question.version == "too_early"
    moment = versions[-1].written_at - dt.timedelta(days=2) if early else version.written_at
    # People name a minute, so take the next whole one, and the version that was current at that time.
    moment = moment.astimezone(context.lake.zone).replace(second=0, microsecond=0) + dt.timedelta(minutes=1)
    ask = question.ask.format(moment=f"{moment:%-d %B %Y at %H:%M}")
    found = (
        None if early else await context.lake.version_at(moment, catalog.model, catalog.release.gold_version)
    )
    return Asked(question.model_copy(update={"ask": ask}), found)


async def _expected(asked: Asked, context: Context) -> list[float]:
    """The numbers that the SQL finds. Today's data is read from `serving`, so not from where the agent reads it."""
    queries = [sql for sql in (asked.question.sql, *(also.sql for also in asked.question.also)) if sql]
    return [await _number(sql, asked.version, context) for sql in queries]


async def _number(sql: str, version: Version | None, context: Context) -> float:
    if version is None:
        rows = await context.warehouse.query(sql)
    else:
        rows = await context.lake.query(sql.format(version=version.number))
    return ONE_NUMBER.validate_python([value for row in rows for value in row.values()])[0]


async def evaluate(questions: list[Question], context: Context) -> list[Outcome]:
    outcomes: list[Outcome] = []
    chats: dict[str, str] = {}
    catalog = await read_catalog(context.warehouse, context.lake)
    for original in questions:
        asked = await _with_moment(original, context, catalog)
        if asked is None:
            outcomes.append(Outcome(original, [], Answer(), NOT_ASKED))
            print(f"--  {original.id}: {NOT_ASKED}", flush=True)
            continue
        question = asked.question
        chat = chats[question.id] = chats.get(question.follows or "") or uuid.uuid4().hex
        expected = await _expected(asked, context)
        answer = Answer()
        async for answer in run_agent(question.ask, chat, USER, context):
            pass
        problem = judge(question, expected, answer)
        outcomes.append(Outcome(question, expected, answer, problem))
        print(
            f"{'ok ' if not problem else 'NO '} {question.id}: {problem or answer.blocked or answer.text}"[
                :220
            ],
            flush=True,
        )
    return outcomes


def report(everything: list[Outcome], model: str, state: str) -> str:
    outcomes = [outcome for outcome in everything if outcome.problem != NOT_ASKED]
    right = [outcome for outcome in outcomes if not outcome.problem]
    share = len(right) / len(outcomes)
    withheld = sum(outcome.answer.withheld for outcome in outcomes)
    shown = sum(bool(invented(outcome.answer)) for outcome in outcomes)
    skipped = len(everything) - len(outcomes)
    cost = sum(outcome.answer.usage.cost_usd for outcome in outcomes if outcome.answer.usage)
    seconds = sorted(outcome.answer.usage.duration_ms / 1000 for outcome in outcomes if outcome.answer.usage)
    kinds = list(dict.fromkeys(outcome.question.kind for outcome in outcomes))
    lines = [
        "# Evaluation of the AI agent",
        "",
        f"Made by `python -m evals.run` on {dt.date.today():%-d %B %Y}, with {model} on {state}.",
        "",
        f"**{len(right)} of {len(outcomes)} answers are right: {share:.0%}.** The target is {TARGET:.0%}.",
        "",
        f"- Answers that show a figure their own result doesn't have: {shown}.",
        f"- Answers that our code withheld because of such a figure: {withheld}. They count as wrong.",
        f"- Questions not asked, because no older version of the data is kept: {skipped}.",
        f"- Cost: ${cost:.2f} in total. Half of the answers took less than {seconds[len(seconds) // 2]:.0f} seconds.",
        "",
        "Each expected number comes from SQL written by hand in `questions.yaml`, run on the same data. An answer is right if:",
        "",
        "- it has that number, and a change goes in the right direction,",
        "- it rests on the right metric and exactly the right days, and",
        "- it shows no other figure than its own result has.",
        "",
        "| Kind | Right | Asked |",
        "|---|---|---|",
    ]
    for kind in kinds:
        of_kind = [outcome for outcome in outcomes if outcome.question.kind == kind]
        lines.append(f"| {kind} | {sum(not outcome.problem for outcome in of_kind)} | {len(of_kind)} |")
    lines += ["", "| Question | Expected | Answer | Right? |", "|---|---|---|---|"]
    for question, expected, answer, problem in everything:
        numbers = " and ".join(f"{number:,.2f}".removesuffix(".00") for number in expected)
        wanted = numbers or {"ask": "asks back", "decline": "declines"}.get(question.expect, "")
        said = f"Refused because {answer.blocked}" if answer.blocked else answer.text
        cells = [question.ask, wanted, said.replace("\n", " ").replace("|", "/"), problem or "yes"]
        lines.append(f"| {' | '.join(cells)} |")
    return "\n".join(lines) + "\n"


def chosen(questions: list[Question], only: str | None) -> list[Question]:
    """All questions, or one with the chain it follows."""
    if only is None:
        return questions
    by_id = {question.id: question for question in questions}
    chain = [by_id[only]]
    while chain[0].follows:
        chain.insert(0, by_id[chain[0].follows])
    return chain


def read_questions() -> list[Question]:
    return QUESTIONS.validate_python(yaml.safe_load((FOLDER / "questions.yaml").read_text()))


async def main(only: str | None) -> int:
    settings = Settings.from_environment()
    with tempfile.TemporaryDirectory() as folder:  # these chats don't belong in the user's list
        context = Context.from_settings(settings.model_copy(update={"data_dir": Path(folder)}))
        catalog = await read_catalog(context.warehouse, context.lake)
        outcomes = await evaluate(chosen(read_questions(), only), context)
    if only is None:
        _ = (FOLDER / "report.md").write_text(report(outcomes, settings.model, catalog.state))
    asked = [outcome for outcome in outcomes if outcome.problem != NOT_ASKED]
    return 0 if sum(not outcome.problem for outcome in asked) >= TARGET * len(asked) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else None)))
