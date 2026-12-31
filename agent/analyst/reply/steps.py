"""The steps the chat shows: Claude's tool calls, thoughts and notes, with each result as it returns."""

import dataclasses
import json
import re
from typing import Literal

from claude_agent_sdk import (
    AssistantMessage,
    ContentBlock,
    Message,
    ResultMessage,
    TextBlock,
    ThinkingBlock,
    ToolResultBlock,
    ToolUseBlock,
)
from pydantic import BaseModel

from analyst.guard.numbers import hide_numbers
from analyst.reply.messages import (
    as_json,
    assistant_blocks,
    result_text,
    tool_results,
)
from app.contract import Answer, Step

HIDDEN_TOOLS = {"StructuredOutput"}
SERVER_PREFIX = re.compile(r"^mcp__\w+?__")
LABEL_LIMIT = 90
RESULT_LIMIT = 100


class StepArgs(BaseModel):
    sql: str = ""


def record_steps(turn: Answer, message: Message) -> None:
    """Log the message for the message panel, then turn what the analyst did into steps."""
    turn.messages.append(as_json(_without_reply(message)))
    for block in assistant_blocks(message):
        if step := _step_for(block):
            turn.steps.append(step)
    for result in tool_results(message):
        if step := _step_by_call(turn, result.tool_use_id):
            _finish(step, result)


def _without_reply(message: Message) -> Message:
    """The message without the answer and without figures in thoughts and notes: those aren't checked at this point."""
    if isinstance(message, ResultMessage):
        return dataclasses.replace(message, structured_output=None, result=None)
    if not isinstance(message, AssistantMessage):
        return message
    blocks: list[ContentBlock] = []
    for block in message.content:
        if isinstance(block, TextBlock):
            blocks.append(TextBlock(hide_numbers(block.text)))
        elif isinstance(block, ThinkingBlock):
            blocks.append(dataclasses.replace(block, thinking=hide_numbers(block.thinking)))
        elif not (isinstance(block, ToolUseBlock) and block.name in HIDDEN_TOOLS):
            blocks.append(block)
    return dataclasses.replace(message, content=blocks)


def _step_for(block: ContentBlock) -> Step | None:
    if isinstance(block, ToolUseBlock) and block.name not in HIDDEN_TOOLS:
        return _started(block)
    if isinstance(block, ThinkingBlock) and block.thinking.strip():
        return _written("thinking", hide_numbers(block.thinking))
    if isinstance(block, TextBlock) and block.text.strip():
        return _written("note", hide_numbers(block.text))
    return None


def _started(call: ToolUseBlock) -> Step:
    name = SERVER_PREFIX.sub("", call.name)
    args = StepArgs.model_validate(call.input)
    label = args.sql or json.dumps(call.input)
    step = Step(tool=name, input=_one_line(label), full_input=call.input)
    step.tool_use_id = call.id
    return step


def _written(kind: Literal["thinking", "note"], text: str) -> Step:
    """A thought or note Claude wrote between tool calls; its full text opens under it."""
    step = Step(kind=kind, tool=kind, input=_one_line(text))
    step.done("", text.strip())
    return step


def _finish(step: Step, result: ToolResultBlock) -> None:
    text = result_text(result)
    failed = bool(result.is_error)
    step.done(_first_line(text, "failed" if failed else "nothing found"), text, ok=not failed)


def _step_by_call(turn: Answer, tool_use_id: str) -> Step | None:
    return next((step for step in turn.steps if step.tool_use_id == tool_use_id), None)


def _one_line(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()[:LABEL_LIMIT]


def _first_line(text: str, otherwise: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[0][:RESULT_LIMIT] if lines else otherwise
