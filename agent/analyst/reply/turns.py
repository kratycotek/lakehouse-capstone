"""Build the Answer the chat draws from the SDK's message stream."""

import re
from pathlib import Path
from typing import ClassVar

from claude_agent_sdk import Message, ResultMessage, StreamEvent, SystemMessage
from pydantic import BaseModel, ConfigDict, Field

from analyst.guard.numbers import numbers_in, unsupported_numbers
from analyst.reply.charts import fit_chart, in_drawing_order
from analyst.reply.draft import DraftStream
from analyst.reply.insights import record_insights, usage
from analyst.reply.messages import result_text, structured_output, tool_results
from analyst.reply.steps import record_steps
from analyst.reply.trace import TraceRecorder
from analyst.semantic.model import Metric
from analyst.tools.results import Result, Results
from app.contract import Answer, Chart, Usage

STOPPED = {
    "error_max_turns": "it took more steps than one answer may",
    "error_max_budget_usd": "it reached the spending limit for one answer",
}
STOPPED_EARLY = "Stopped before the agent wrote an answer."
THINKING = "thinking_tokens"
RESULT_ID = re.compile(r"^Query (\w+):")


class Reply(BaseModel):
    """The agent's final reply, enforced by output_format."""

    model_config: ClassVar[ConfigDict] = ConfigDict(use_attribute_docstrings=True, extra="forbid")

    answer: str
    """Plain sentences; the rows show separately as a table."""
    query: str | None
    """The id of the result the answer rests on, from its first line 'Query <id>: ...'. Null when it rests on none."""
    chart: Chart | None
    """A chart of that result's rows, when they compare several values. Null for a single figure."""
    refused: str | None
    """Why you don't answer, as words that follow 'Refused because', when the question isn't about the shop's data or asks to change something. Null otherwise, also when the data can't answer it."""
    choices: list[str] = Field(max_length=3)
    """2 or 3 complete business questions, only when the question was vague. Empty otherwise."""

    @classmethod
    def plain(cls, text: str) -> "Reply":
        return cls(answer=text, query=None, chart=None, refused=None, choices=[])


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
        metrics: dict[str, Metric],
        traces_dir: Path | None,
    ):
        self.turn: Answer = Answer()
        self._prompt: str = prompt
        self._note: str | None = note
        self._before: Usage | None = before
        self._results: Results = results
        self._metrics: dict[str, Metric] = metrics
        self._trace: TraceRecorder | None = TraceRecorder(prompt, traces_dir) if traces_dir else None
        self._draft: DraftStream = DraftStream()
        self._earlier_answers: list[str] = []
        self._found: dict[str, Result] = {}

    def add(self, message: Message) -> Answer:
        if isinstance(message, StreamEvent):
            if text := self._draft.feed(message):
                self.turn.draft = "\n\n".join([*self._earlier_answers, text])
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
            named = RESULT_ID.match(result_text(block))
            if named and (result := self._results.get(named[1])):
                self._found[result.id] = result

    def _finish(self, message: ResultMessage) -> None:
        reply = Reply.model_validate(structured_output(message) or Reply.plain(message.result or ""))
        turn = self.turn
        turn.text = "\n\n".join(filter(None, [*(self._earlier_answers or [self._note]), reply.answer]))
        turn.draft = ""
        turn.choices = reply.choices
        turn.blocked = None if turn.stopped else reply.refused or _stopped(message)
        if result := self._found.get(reply.query or "") or self._results.get(reply.query or ""):
            self._show(result, reply.chart)
        self._check_numbers(reply.answer)
        turn.usage = usage(message, self._before)
        if self._trace:
            turn.trace_url = self._trace.finish(turn.usage.cost_usd)

    def _show(self, result: Result, chart: Chart | None) -> None:
        """The only place where the answer's SQL, rows and chart are set."""
        turn, rows = self.turn, result.rows
        turn.chart = fit_chart(chart, rows) if chart else None
        turn.rows = in_drawing_order(turn.chart, rows) if turn.chart else rows
        turn.sql, turn.basis = result.sql, result.basis
        turn.warnings += [warning for warning in result.warnings if warning not in turn.warnings]
        used = (self._metrics[name] for name in result.metrics if name in self._metrics)
        turn.definitions = [f"**{metric.name}**: {metric.description}" for metric in used]

    def _check_numbers(self, answer: str) -> None:
        """Warn about numbers that no query of this answer returned and that weren't in the question."""
        rows = [row for result in self._found.values() for row in result.rows]
        if missing := unsupported_numbers(answer, rows, given=numbers_in(self._prompt)):
            self.turn.warnings.append(f"Not found in any query result: {', '.join(missing)}")


def _stopped(result: ResultMessage) -> str | None:
    """Why a run ended without its reply, phrased to follow 'Refused because'."""
    if not result.is_error and result.subtype == "success":
        return None
    return STOPPED.get(result.subtype, f"the run failed: {result.result or result.subtype}")
