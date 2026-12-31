"""The agent's options: https://code.claude.com/docs/en/agent-sdk/python#claudeagentoptions"""

import hashlib
from pathlib import Path

from claude_agent_sdk import ClaudeAgentOptions
from pydantic_core import to_json

from analyst.catalog import Catalog
from analyst.context import Context
from analyst.reply.turns import Reply
from analyst.tools.results import Results
from analyst.tools.server import SERVER, agent_tools, allowed_tools, tool_server

PROMPTS = Path(__file__).parent / "prompts"
ECHO_USER_MESSAGES: dict[str, str | None] = {"replay-user-messages": None}


def agent_options(
    context: Context, catalog: Catalog, results: Results, resume: str | None
) -> ClaudeAgentOptions:
    settings = context.settings
    return ClaudeAgentOptions(
        model=settings.model,
        system_prompt=instructions(catalog),
        tools=[],  # none of the built-in tools, so no files and no shell
        mcp_servers={SERVER: tool_server(agent_tools(catalog, context.lake, results, context.decisions))},
        allowed_tools=allowed_tools(),
        output_format={"type": "json_schema", "schema": Reply.model_json_schema()},
        permission_mode="dontAsk",
        setting_sources=[],
        resume=resume,
        thinking={"type": "adaptive", "display": "summarized"},
        include_partial_messages=True,
        extra_args=ECHO_USER_MESSAGES,
        max_turns=settings.max_turns,
        max_budget_usd=settings.max_budget_usd,
        verbatim_prompts=True,  # otherwise "@/path" in a question would read that file
    )


def session_state(context: Context, catalog: Catalog) -> str:
    """Changes with the data and the definitions, and also with the instructions, tools and reply form of the agent.

    A chat remembers which tools it used. After an update it would call one that is gone, so it starts afresh instead.
    """
    agent = hashlib.sha256(instructions(catalog).encode())
    agent.update(to_json(Reply.model_json_schema()))
    for tool in agent_tools(catalog, context.lake, Results(), context.decisions):
        agent.update(to_json([tool.name, tool.description, tool.input_schema]))
    return f"{catalog.state}, agent {agent.hexdigest()[:8]}"


def instructions(catalog: Catalog) -> str:
    """The fixed rules, and the names from the Ossie file. No formula or table is written in the rules."""
    return f"{(PROMPTS / 'analyst.md').read_text()}\n<catalog>\n{catalog.menu()}\n</catalog>\n"
