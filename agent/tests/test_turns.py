import pytest
from claude_agent_sdk import (
    AssistantMessage,
    ResultMessage,
    TextBlock,
    ToolResultBlock,
    ToolUseBlock,
    UserMessage,
)

from analyst.catalog import Catalog
from analyst.chat.sessions import Saved
from analyst.guard.numbers import hide_numbers
from analyst.reply.turns import WITHHELD, Reply, Shown, TurnBuilder
from analyst.tools.results import Result, Results
from app.contract import Answer

RESULT = Result(
    id="abc123",
    kind="free SQL",
    sql="SELECT 1",
    rows=[{"visits": 23377}],
    period="2016-11-01 to 2017-02-28",
    warnings=["Careful"],
    metrics=["sessions"],
    state="gold 7",
    release="gold 7",
)


def finished(
    catalog: Catalog, answer: str, queries: list[str], question: str = "How many?", *others: Result
) -> Answer:
    results = Results()
    for result in (*others, RESULT):
        results.add(result)
    builder = TurnBuilder(question, None, None, results, catalog.model, traces_dir=None)
    for result in (*others, RESULT):
        found = ToolResultBlock(tool_use_id="1", content=[{"type": "text", "text": result.for_agent()}])
        _ = builder.add(UserMessage(content=[found]))
    tables = [Shown(query=name, title="Visits", chart=None) for name in queries]
    reply = Reply(answer=answer, tables=tables, refused=None, choices=[])
    return builder.add(
        ResultMessage(
            subtype="success",
            duration_ms=1,
            duration_api_ms=1,
            is_error=False,
            num_turns=1,
            session_id="s",
            structured_output=reply.model_dump(),
        )
    )


def test_rows_sql_and_label_come_from_the_result(catalog: Catalog):
    turn = finished(catalog, "There were 23,377 visits.", ["abc123"])
    [table] = turn.tables
    assert (table.sql, table.rows, turn.warnings) == ("SELECT 1", [{"visits": 23377}], ["Careful"])
    assert table.basis == "Not a governed metric, not confirmed · 2016-11-01 to 2017-02-28 · gold 7"
    assert turn.definitions[0].startswith("**sessions**")


@pytest.mark.parametrize("answer", ["There were 99,999 visits.", "There were 17 orders."])
@pytest.mark.parametrize("queries", [["abc123"], [], ["nope"]])
def test_an_invented_number_is_never_shown_or_remembered(catalog: Catalog, answer: str, queries: list[str]):
    turn = finished(catalog, answer, queries)
    assert turn.text == WITHHELD
    assert all(number not in turn.model_dump_json() for number in ("99,999", "17 orders"))
    result = ResultMessage("success", 1, 1, False, 1, "s")
    assert Saved(user="me", state="x").answered(result, "q", turn, facts_kept=5, title_length=60).facts == []


def test_a_number_without_a_named_query_still_shows_where_it_comes_from(catalog: Catalog):
    turn = finished(catalog, "There were 23,377 visits.", [])
    assert turn.text == "There were 23,377 visits."
    assert [table.sql for table in turn.tables] == ["SELECT 1"]


def test_numbers_stay_hidden_while_the_answer_is_written():
    assert hide_numbers("Revenue was $116,111.60 in total") == "Revenue was $… in total"


def test_an_unknown_result_shows_nothing(catalog: Catalog):
    turn = finished(catalog, "Hello.", ["nope"])
    assert turn.tables == []


def test_a_number_from_the_question_is_not_evidence(catalog: Catalog):
    turn = finished(catalog, "Yes, revenue was $250.", [], "Wasn't revenue $250?")
    assert (turn.text, turn.withheld) == (WITHHELD, True)


def test_a_number_from_another_result_is_not_evidence(catalog: Catalog):
    other = RESULT.model_copy(update={"id": "def456", "rows": [{"orders": 1450}]})
    assert finished(catalog, "There were 1,450 orders.", ["abc123"], "?", other).withheld
    assert not finished(catalog, "There were 1,450 orders.", ["def456"], "?", other).withheld


def test_the_unchecked_reply_and_notes_never_reach_the_page(catalog: Catalog):
    builder = TurnBuilder("?", None, None, Results(), catalog.model, traces_dir=None)
    reply = ToolUseBlock(id="1", name="StructuredOutput", input={"answer": "It was $98,765."})
    turn = builder.add(AssistantMessage(content=[TextBlock("Probably $98,765."), reply], model="m"))
    assert "Probably $…" in turn.model_dump_json()
    assert "98,765" not in turn.model_dump_json()


def test_an_answer_can_rest_on_several_queries(catalog: Catalog):
    other = RESULT.model_copy(update={"id": "def456", "rows": [{"orders": 1450}], "sql": "SELECT 2"})
    turn = finished(catalog, "There were 23,377 visits and 1,450 orders.", ["def456", "abc123"], "?", other)
    assert not turn.withheld
    assert [(table.sql, table.rows) for table in turn.tables] == [
        ("SELECT 2", [{"orders": 1450}]),
        ("SELECT 1", [{"visits": 23377}]),
    ]
    assert turn.warnings == ["Careful"]  # both have it, and it is said once


def test_a_chat_from_before_still_shows_its_table():
    saved = {"text": "Old.", "sql": "SELECT 1", "basis": "gold 7", "rows": [{"visits": 1}], "chart": None}
    [table] = Answer.model_validate(saved).tables
    assert (table.sql, table.basis, table.rows) == ("SELECT 1", "gold 7", [{"visits": 1}])
    again = Answer.model_validate_json(Answer(text="New.", tables=[table]).model_dump_json())
    assert again.tables == [table]
