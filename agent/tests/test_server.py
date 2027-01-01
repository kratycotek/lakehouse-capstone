import asyncio
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from analyst.catalog import Catalog
from analyst.chat.sessions import NotOwner, Saved, Sessions
from analyst.context import Context, Settings
from analyst.options import agent_options, instructions, session_state
from analyst.run_agent import run_agent
from analyst.tools import query_metric
from analyst.tools.results import Results, ResultsByChat
from app.server import app
from tests.test_turns import RESULT


def test_the_page_loads():
    assert "GA analyst" in TestClient(app).get("/").text


def test_the_server_decides_who_someone_is():
    assert TestClient(app).get("/api/chats").status_code == 401
    cookie = TestClient(app).get("/").headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie


def test_a_chat_can_not_use_the_results_of_another():
    results = ResultsByChat()
    results.of("mine").add(RESULT)
    assert results.of("mine").get(RESULT.id)
    assert results.of("yours").get(RESULT.id) is None


def test_the_agent_gets_only_our_tools(catalog: Catalog, tmp_path: Path):
    context = Context.from_settings(Settings(database_url="unused", data_dir=tmp_path))
    options = agent_options(context, catalog, Results(), resume=None)
    assert options.tools == []
    assert all(name.startswith("mcp__analytics__") for name in options.allowed_tools)


def test_the_instructions_name_metrics_but_hold_no_formula(catalog: Catalog):
    text = instructions(catalog)
    assert all(name in text for name in catalog.model.metrics)
    assert "SUM(" not in text


def test_a_chat_belongs_to_its_owner_and_restarts_on_new_data(tmp_path: Path):
    sessions = Sessions(tmp_path / "sessions.json")
    sessions.save("chat", Saved(user="me", state="gold 1", session_id="s"))
    assert sessions.lookup("chat", "me", "gold 1").saved.session_id == "s"
    assert sessions.lookup("chat", "me", "gold 2").saved.session_id is None
    with pytest.raises(NotOwner):
        _ = sessions.lookup("chat", "someone else", "gold 1")


def test_says_so_when_the_database_is_down(tmp_path: Path):
    settings = Settings(database_url="postgresql://serving@localhost:1/serving", data_dir=tmp_path)

    async def ask():
        return [turn async for turn in run_agent("Revenue?", "chat", "me", Context.from_settings(settings))]

    assert asyncio.run(ask())[-1].blocked == "the database can't be reached"


def test_a_chat_starts_afresh_when_the_agent_has_other_tools(
    catalog: Catalog, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """An old chat would call a tool that is gone."""
    context = Context.from_settings(Settings(database_url="unused", data_dir=tmp_path))
    before = session_state(context, catalog)
    assert before == session_state(context, catalog)
    monkeypatch.setattr(query_metric, "DESCRIPTION", "Something else")
    assert session_state(context, catalog) != before
