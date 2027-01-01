"""Build the Answer the chat draws from the SDK's message stream."""

import logging
import re
from pathlib import Path
from typing import ClassVar, NamedTuple

from claude_agent_sdk import Message, ResultMessage, StreamEvent, SystemMessage
from pydantic import BaseModel, ConfigDict, Field

from analyst.guard.numbers import constraints, hide_numbers, numbers_in, row_counts, unsupported_numbers
from analyst.reply.charts import fit_chart, in_drawing_order
from analyst.reply.draft import DraftStream
from analyst.reply.insights import record_insights, usage
from analyst.reply.messages import result_text, structured_output, tool_results
from analyst.reply.steps import record_steps
from analyst.reply.trace import TraceRecorder
from analyst.semantic.model import SemanticModel
from analyst.tools.results import Result, Results
from app.contract import Answer, Chart, Column, Table, Usage

logger = logging.getLogger(__name__)
STOPPED = {
    "error_max_turns": "it took more steps than one answer may",
    "error_max_budget_usd": "it reached the spending limit for one answer",
}
STOPPED_EARLY = "Stopped before the agent wrote an answer."
WITHHELD = "I wrote an answer with a number that its queries didn't return, so I don't show it. Please ask again, or look at the rows below if there are any."
THINKING = "thinking_tokens"
MAX_TABLES = 4
RESULT_ID = re.compile(r"^Query (\w+):")


class Shown(BaseModel):
    """One result that the answer rests on."""

    model_config: ClassVar[ConfigDict] = ConfigDict(use_attribute_docstrings=True, extra="forbid")

    query: str
    """The id of the result, from its first line 'Query <id>: ...'."""
    title: str
    """A few words over its table, such as 'Revenue by channel, February 2017'. No figures."""
    chart: Chart | None
    """A chart of its rows, when they compare several values. Null for a single figure."""


class Reply(BaseModel):
    """The agent's final reply, enforced by output_format."""

    model_config: ClassVar[ConfigDict] = ConfigDict(use_attribute_docstrings=True, extra="forbid")

    answer: str
    """Plain sentences; the rows show separately as a table."""
    tables: list[Shown] = Field(max_length=MAX_TABLES)
    """Every result the answer rests on, in the order to read them. Empty when it rests on none."""
    refused: str | None
    """Why you don't answer, as words that follow 'Refused because', when the question isn't about the shop's data or asks to change something. Null otherwise, also when the data can't answer it."""
    choices: list[str] = Field(max_length=3)
    """2 or 3 complete business questions, only when the question was vague. Empty otherwise."""

    @classmethod
    def plain(cls, text: str) -> "Reply":
        return cls(answer=text, tables=[], refused=None, choices=[])


class Evidence(NamedTuple):
    """A result, with the words and the chart that the agent chose for it."""

    result: Result
    title: str
    chart: Chart | None


class ThinkingProgress(BaseModel):
    estimated_tokens: int = 0


class TurnBuilder:
    """Fold each message into the answer: the draft and steps as they happen, then the reply and its result."""

    def __init__(
        self,
        prompt: str,
        note: str | None,
        before: Usage | None,
        results: Results,
        model: SemanticModel,
        traces_dir: Path | None,
    ):
        self.turn: Answer = Answer()
        self._prompt: str = prompt
        self._note: str | None = note
        self._before: Usage | None = before
        self._results: Results = results
        self._model: SemanticModel = model
        self._trace: TraceRecorder | None = TraceRecorder(prompt, traces_dir) if traces_dir else None
        self._draft: DraftStream = DraftStream()
        self._earlier_answers: list[str] = []
        self._found: dict[str, Result] = {}
        self._told: list[str] = []
        """What the tools said, for the facts about older versions."""

    def add(self, message: Message) -> Answer:
        if isinstance(message, StreamEvent):
            if text := self._draft.feed(message):
                self.turn.draft = "\n\n".join([*self._earlier_answers, hide_numbers(text)])
            return self.turn
        if isinstance(message, SystemMessage) and message.subtype == THINKING:
            self.turn.thinking_estimate = ThinkingProgress.model_validate(message.data).estimated_tokens
            return self.turn
        self.turn.thinking_estimate = 0
        record_steps(self.turn, message)
        record_insights(self.turn, message)
        if self._trace:
            self._trace.add(message)
        if isinstance(message, ResultMessage):
            self._finish(message)
        else:
            self._remember_results(message)
        return self.turn

    def carry_on(self) -> None:
        """Keep the answer just given, before the agent answers a late follow-up in the same turn."""
        self._earlier_answers, self.turn.text = [self.turn.text], ""

    def finish_stopped(self) -> None:
        """Keep what a stopped answer had written, so the turn still reads as finished."""
        self.turn.text = self.turn.text or self.turn.draft or STOPPED_EARLY
        self.turn.draft = ""
        for step in self.turn.steps:
            if step.kind == "tool" and not step.result:
                step.done("stopped", ok=False)

    def _remember_results(self, message: Message) -> None:
        for block in tool_results(message):
            text = result_text(block)
            self._told.append(text)
            named = RESULT_ID.match(text)
            if named and (result := self._results.get(named[1])):
                self._found[result.id] = result

    def _finish(self, message: ResultMessage) -> None:
        reply = Reply.model_validate(structured_output(message) or Reply.plain(message.result or ""))
        turn = self.turn
        answer = self._checked(reply)
        turn.text = "\n\n".join(filter(None, [*(self._earlier_answers or [self._note]), answer]))
        turn.draft = ""
        turn.choices = reply.choices
        turn.blocked = None if turn.stopped else reply.refused or _stopped(message)
        for evidence in self._evidence(reply):
            self._show(evidence)
        turn.usage = usage(message, self._before)
        if self._trace:
            turn.trace_url = self._trace.finish(turn.usage.cost_usd)

    def _show(self, evidence: Evidence) -> None:
        """The only place where an answer gets its tables, charts and SQL."""
        turn, result = self.turn, evidence.result
        chart = None if turn.withheld or not evidence.chart else fit_chart(evidence.chart, result.rows)
        turn.tables.append(
            Table(
                title="" if turn.withheld else evidence.title,
                rows=in_drawing_order(chart, result.rows) if chart else result.rows,
                chart=chart,
                sql=result.sql,
                columns=self._columns(result),
                note=result.note,
                basis=result.basis,
            )
        )
        used = (self._model.metrics[name] for name in result.metrics if name in self._model.metrics)
        _extend(turn.warnings, result.warnings)
        _extend(turn.definitions, [f"**{metric.name}**: {metric.description}" for metric in used])

    def _columns(self, result: Result) -> dict[str, Column]:
        """The type and meaning of each column in the tables that this result read."""
        return {
            f"{name}.{field.name}": Column(type=field.datatype, meaning=field.description)
            for name in result.datasets
            for field in self._model.datasets[name].fields
        }

    def _evidence(self, reply: Reply) -> list[Evidence]:
        """The results behind the answer. If the agent forgot to name any, the last one it asked for."""
        named = {shown.query: shown for shown in reply.tables}
        found = [
            Evidence(result, shown.title, shown.chart)
            for query, shown in named.items()
            if (result := self._found.get(query) or self._results.get(query))
        ]
        if named or not numbers_in(reply.answer) or not self._found:
            return found
        return [Evidence(next(reversed(self._found.values())), "", None)]

    def _checked(self, reply: Reply) -> str:
        """The answer, or a notice instead if it has a number that its own results don't have. The rows still show."""
        results = [evidence.result for evidence in self._evidence(reply)]
        shown = "\n".join([reply.answer, reply.refused or "", *_labels(reply)])
        for result in results:
            shown = row_counts(result.rows).sub("", shown)
        missing = unsupported_numbers(
            shown,
            rows=[row for result in results for row in result.rows],
            given=constraints(self._prompt, [value for result in results for value in result.filtered_on]),
            told="\n".join([*self._told, *(_about(result) for result in results)]),
        )
        if not missing:
            return reply.answer
        # The numbers go to the log only. In a warning, people would read them after all.
        logger.warning("Withheld an answer with unsupported numbers: %s", ", ".join(missing))
        self.turn.withheld = True
        reply.refused = None
        return WITHHELD


def _about(result: Result) -> str:
    """What our own code says about a result: its version, and how long its periods are."""
    return "\n".join([result.basis, result.note, *(f"{days} days" for days in result.period_days)])


def _labels(reply: Reply) -> list[str]:
    """The words around the tables. A figure there needs support as well."""
    charts = [shown.chart for shown in reply.tables if shown.chart]
    markers = [marker.label for chart in charts for marker in chart.markers]
    return [*(shown.title for shown in reply.tables), *(chart.title for chart in charts), *markers]


def _extend(lines: list[str], more: list[str]) -> None:
    """Two results often share a warning or a definition. It is said once."""
    lines += [line for line in dict.fromkeys(more) if line not in lines]


def _stopped(result: ResultMessage) -> str | None:
    """Why a run ended without its reply, phrased to follow 'Refused because'."""
    if not result.is_error and result.subtype == "success":
        return None
    return STOPPED.get(result.subtype, f"the run failed: {result.result or result.subtype}")
