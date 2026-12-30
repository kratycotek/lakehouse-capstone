"""The agent's tools, served over MCP inside this process. Each tool has its own file."""

from collections.abc import Awaitable, Callable

from claude_agent_sdk import McpSdkServerConfig, SdkMcpTool, ToolAnnotations, create_sdk_mcp_server
from pydantic import BaseModel, ValidationError

from analyst.guard.log import DecisionLog
from analyst.json_values import JSON_OBJECT, Json
from analyst.semantic.catalog import Catalog
from analyst.semantic.request import BadRequest, MetricRequest
from analyst.tools import (
    describe_dataset,
    explain_change,
    explain_result,
    list_metrics,
    query_metric,
    run_readonly_sql,
)
from analyst.tools.results import Result, Results
from analyst.warehouse import QueryError, Warehouse

SERVER = "analytics"
TOOL_NAMES = [
    "list_metrics",
    "describe_dataset",
    "query_metric",
    "explain_change",
    "run_readonly_sql",
    "explain_result",
]
ALLOWED = [f"mcp__{SERVER}__{name}" for name in TOOL_NAMES]


class NoArgs(BaseModel):
    pass


def tool_server(
    catalog: Catalog, warehouse: Warehouse, results: Results, decisions: DecisionLog
) -> McpSdkServerConfig:
    async def metrics(_: NoArgs) -> str:
        return list_metrics.list_metrics(catalog)

    async def dataset(args: describe_dataset.Args) -> str:
        return await describe_dataset.describe_dataset(args, catalog, warehouse)

    async def metric(args: MetricRequest) -> Result:
        return await query_metric.query_metric(args, catalog, warehouse)

    async def change(args: explain_change.Args) -> Result:
        return await explain_change.explain_change(args, catalog, warehouse)

    async def free_sql(args: run_readonly_sql.Args) -> Result:
        return await run_readonly_sql.run_readonly_sql(args, catalog, warehouse)

    async def explain(args: explain_result.Args) -> str:
        return explain_result.explain_result(args, catalog, results)

    return create_sdk_mcp_server(
        SERVER,
        tools=[
            _tool("list_metrics", list_metrics.DESCRIPTION, NoArgs, metrics, results, decisions),
            _tool(
                "describe_dataset",
                describe_dataset.DESCRIPTION,
                describe_dataset.Args,
                dataset,
                results,
                decisions,
            ),
            _tool("query_metric", query_metric.DESCRIPTION, MetricRequest, metric, results, decisions),
            _tool(
                "explain_change", explain_change.DESCRIPTION, explain_change.Args, change, results, decisions
            ),
            _tool(
                "run_readonly_sql",
                run_readonly_sql.DESCRIPTION,
                run_readonly_sql.Args,
                free_sql,
                results,
                decisions,
            ),
            _tool(
                "explain_result", explain_result.DESCRIPTION, explain_result.Args, explain, results, decisions
            ),
        ],
    )


def _tool[Args: BaseModel](
    name: str,
    description: str,
    form: type[Args],
    run: Callable[[Args], Awaitable[str | Result]],
    results: Results,
    decisions: DecisionLog,
) -> SdkMcpTool[dict[str, Json]]:
    """Check the arguments, run the tool, log it, and turn a refusal into a hint for the agent."""

    async def handler(raw: dict[str, Json]) -> dict[str, Json]:
        with decisions.timed(name, raw) as entry:
            try:
                found = await run(form.model_validate(raw))
                if isinstance(found, Result):
                    results.add(found)
                    entry.sql, entry.rows = found.sql, len(found.rows)
                    found = found.for_agent()
                text = found
            except ValidationError as error:
                text = "; ".join(f"{problem['loc']}: {problem['msg']}" for problem in error.errors())
                entry.error = "bad arguments"
            except (BadRequest, QueryError) as error:
                text = entry.error = str(error)
        shown = f"Error: {text}" if entry.error else text
        return {"content": [{"type": "text", "text": shown}], "is_error": bool(entry.error)}

    schema = JSON_OBJECT.validate_python(form.model_json_schema())
    return SdkMcpTool(name, description, schema, handler, ToolAnnotations(readOnlyHint=True))
