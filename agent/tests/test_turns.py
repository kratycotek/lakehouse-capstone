from claude_agent_sdk import ResultMessage, ToolResultBlock, UserMessage

from analyst.reply.turns import TurnBuilder
from analyst.semantic.catalog import Catalog
from analyst.tools.results import Result, Results
from app.contract import Answer

RESULT = Result(
    id="abc123",
    governed=False,
    sql="SELECT 1",
    rows=[{"visits": 23377}],
    period="2016-11-01 to 2017-02-28",
    warnings=["Careful"],
    metrics=["sessions"],
    state="gold 7",
)


def finished(catalog: Catalog, answer: str, query: str | None) -> Answer:
    results = Results()
    results.add(RESULT)
    builder = TurnBuilder("How many?", None, None, results, catalog.model.metrics, traces_dir=None)
    found = ToolResultBlock(tool_use_id="1", content=[{"type": "text", "text": RESULT.for_agent()}])
    _ = builder.add(UserMessage(content=[found]))
    reply: dict[str, object] = {
        "answer": answer,
        "query": query,
        "chart": None,
        "refused": None,
        "choices": [],
    }
    return builder.add(
        ResultMessage(
            subtype="success",
            duration_ms=1,
            duration_api_ms=1,
            is_error=False,
            num_turns=1,
            session_id="s",
            structured_output=reply,
        )
    )


def test_rows_sql_and_label_come_from_the_result(catalog: Catalog):
    turn = finished(catalog, "There were 23,377 visits.", "abc123")
    assert (turn.sql, turn.rows, turn.warnings) == ("SELECT 1", [{"visits": 23377}], ["Careful"])
    assert turn.basis == "Not a governed metric, not confirmed · 2016-11-01 to 2017-02-28 · gold 7"
    assert turn.definitions[0].startswith("**sessions**")


def test_an_invented_number_is_flagged(catalog: Catalog):
    turn = finished(catalog, "There were 99,999 visits.", "abc123")
    assert "Not found in any query result: 99,999" in turn.warnings


def test_an_unknown_result_shows_nothing(catalog: Catalog):
    turn = finished(catalog, "Hello.", "nope")
    assert (turn.sql, turn.rows, turn.basis) == (None, None, None)
