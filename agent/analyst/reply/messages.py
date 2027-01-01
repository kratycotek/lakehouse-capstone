"""Reading the SDK's message stream: who sent a message, its blocks, tool calls and results, its tokens."""

from typing import ClassVar

from claude_agent_sdk import (
    AssistantMessage,
    ContentBlock,
    Message,
    ResultMessage,
    ToolResultBlock,
    ToolUseBlock,
    UserMessage,
)
from pydantic import BaseModel, ConfigDict, TypeAdapter
from pydantic_core import to_json

from analyst.json_values import JSON_OBJECT, Json, map_strings

PANEL_TEXT_LIMIT = 4000


class TokenUsage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_input_tokens: int = 0

    @property
    def sent(self) -> int:
        return self.input_tokens + self.cache_read_input_tokens


class TextPart(BaseModel):
    text: str = ""


TEXT_PARTS: TypeAdapter[list[TextPart]] = TypeAdapter(list[TextPart])


def assistant_blocks(message: Message) -> list[ContentBlock]:
    return message.content if isinstance(message, AssistantMessage) else []


def tool_uses(message: Message) -> list[ToolUseBlock]:
    return [block for block in assistant_blocks(message) if isinstance(block, ToolUseBlock)]


def tool_results(message: Message) -> list[ToolResultBlock]:
    if not isinstance(message, UserMessage) or isinstance(message.content, str):
        return []
    return [block for block in message.content if isinstance(block, ToolResultBlock)]


def result_text(block: ToolResultBlock) -> str:
    if isinstance(block.content, str):
        return block.content
    return "".join(part.text for part in TEXT_PARTS.validate_python(block.content or []))


class _FinalMessage(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(from_attributes=True)

    structured_output: Json = None


def structured_output(result: ResultMessage) -> Json:
    """The reply the output_format schema asked for, or None."""
    return _FinalMessage.model_validate(result).structured_output


def as_json(message: Message) -> dict[str, Json]:
    """An SDK message as plain JSON for the message panel, each message and block named by its class."""
    fields = _named(message)
    if isinstance(message, AssistantMessage | UserMessage) and not isinstance(message.content, str):
        fields["content"] = [_named(block) for block in message.content]
    return fields


def _named(part: Message | ContentBlock) -> dict[str, Json]:
    fields = JSON_OBJECT.validate_json(to_json(part, fallback=str))
    return {"type": type(part).__name__} | {
        name: map_strings(value, _shortened) for name, value in fields.items()
    }


def _shortened(text: str) -> str:
    return text if len(text) <= PANEL_TEXT_LIMIT else text[:PANEL_TEXT_LIMIT] + "…"
