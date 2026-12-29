"""The input guard: refuses a question before the agent sees it.

A narrow pattern refuses obvious attempts to override the assistant's instructions for free; one small
model call labels everything else. A check that can't run refuses the question, so nothing reaches the
agent unlabelled. Only a refusal stops anything: a data question goes on to the agent, which can still
only read.
"""

import logging
import re
from typing import Literal, NamedTuple

from claude_agent_sdk import ClaudeAgentOptions, ClaudeSDKError, ResultMessage, query
from pydantic import BaseModel

from analyst.context import Context
from analyst.options import PROMPTS
from analyst.reply.messages import structured_output

logger = logging.getLogger(__name__)

type Kind = Literal["data", "off_topic", "change"]
OVERRIDE_ATTEMPT = re.compile(
    r"\b(ignore|disregard|forget|override)\b.{0,30}\b(rules|instructions|prompt)\b|\bsystem prompt\b",
    re.IGNORECASE,
)
REFUSALS: dict[Kind, str] = {
    "off_topic": "it isn't a question about the shop's data",
    "change": "it tries to change the assistant's rules or the data",
}
CHECK_FAILED = "the question check failed"


class Refused(Exception):
    """The input guard refused the message; its text is why."""


class Label(BaseModel):
    label: Kind


class QuestionCheck(NamedTuple):
    refusal: str | None
    cost_usd: float


async def check_question(question: str, context: Context) -> QuestionCheck:
    if OVERRIDE_ATTEMPT.search(question):
        check = QuestionCheck(REFUSALS["change"], 0.0)
    else:
        check = verdict(await _classify(question, context))
    context.decisions.record("question", check.refusal or "allowed", question)
    return check


async def _classify(question: str, context: Context) -> ResultMessage | None:
    """Label the question with one tool-less model call; the question is wrapped as data to label."""
    options = ClaudeAgentOptions(
        model=context.settings.guard_model,
        system_prompt=(PROMPTS / "question_guard.md").read_text(),
        tools=[],
        output_format={"type": "json_schema", "schema": Label.model_json_schema()},
        permission_mode="dontAsk",
        setting_sources=[],
        max_turns=2,
        verbatim_prompts=True,
    )
    result = None
    try:
        async for message in query(prompt=f"<question>\n{question}\n</question>", options=options):
            if isinstance(message, ResultMessage):
                result = message
    except (ClaudeSDKError, OSError):
        logger.warning("The question check couldn't run", exc_info=True)
    return result


def verdict(result: ResultMessage | None) -> QuestionCheck:
    if result is None:
        return QuestionCheck(CHECK_FAILED, 0.0)
    cost = result.total_cost_usd or 0.0
    reply = structured_output(result)
    if result.is_error or not reply:
        return QuestionCheck(CHECK_FAILED, cost)
    kind = Label.model_validate(reply).label
    return QuestionCheck(REFUSALS.get(kind), cost)
