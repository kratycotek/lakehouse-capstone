"""The agent's options: https://code.claude.com/docs/en/agent-sdk/python#claudeagentoptions"""

from pathlib import Path

from claude_agent_sdk import ClaudeAgentOptions

from analyst.context import Context
from analyst.reply.turns import Reply
from analyst.semantic.catalog import Catalog
from analyst.tools.server import ALLOWED, SERVER, tool_server

PROMPTS = Path(__file__).parent / "prompts"
ECHO_USER_MESSAGES: dict[str, str | None] = {"replay-user-messages": None}


def agent_options(context: Context, catalog: Catalog, resume: str | None) -> ClaudeAgentOptions:
    settings = context.settings
    return ClaudeAgentOptions(
        model=settings.model,
        system_prompt=instructions(catalog),
        tools=[],  # none of the built-in tools, so no files and no shell
        mcp_servers={SERVER: tool_server(catalog, context.warehouse, context.results, context.decisions)},
        allowed_tools=ALLOWED,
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


def instructions(catalog: Catalog) -> str:
    """The fixed rules, and the names from the Ossie file. No formula or table is written in the rules."""
    return f"{(PROMPTS / 'analyst.md').read_text()}\n<catalog>\n{catalog.menu()}\n</catalog>\n"
