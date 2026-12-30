import asyncio
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from analyst.chat.sessions import NotOwner, Saved, Sessions
from analyst.context import Context, Settings
from analyst.options import agent_options, instructions
from analyst.run_agent import run_agent
from analyst.semantic.catalog import Catalog
from app.server import app


def test_the_page_loads():
    assert "GA analyst" in TestClient(app).get("/").text


def test_the_agent_gets_only_our_tools(catalog: Catalog, reader_url: str, tmp_path: Path):
    context = Context.from_settings(Settings(database_url=reader_url, data_dir=tmp_path))
    options = agent_options(context, catalog, resume=None)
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
