"""The settings, and the state every question shares."""

import functools
import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

from pydantic import BaseModel

from analyst.chat.chats import ChatHistory
from analyst.chat.live import LiveAnswers
from analyst.chat.sessions import Sessions
from analyst.guard.log import DecisionLog
from analyst.lake import Lake, LakeSettings, lake_settings
from analyst.tools.results import ResultsByChat
from analyst.warehouse import Warehouse


class Settings(BaseModel):
    database_url: str
    lake: LakeSettings = LakeSettings()
    """The logins that can only read gold. Every answer comes from there."""
    timezone: str = "UTC"
    """For moments such as "yesterday at 15:00"."""
    data_dir: Path = Path(".data")
    model: str = "claude-opus-5-6"
    guard_model: str = "claude-haiku-5-5"
    max_rows: int = 50
    timeout_s: int = 10
    max_turns: int = 20
    max_budget_usd: float = 0.50
    facts_kept: int = 5
    title_length: int = 60
    follow_up_wait_s: float = 30.0
    traces: bool = False
    """Save how long each step of an answer took. Only for finding problems."""

    @classmethod
    def from_environment(cls) -> "Settings":
        """AGENT_MODEL sets `model`, and so on. The password comes on its own, so no URL has to hold it."""
        given = {
            name: os.environ[key]
            for name in cls.model_fields.keys() - {"lake"}
            if (key := f"AGENT_{name.upper()}") in os.environ
        }
        password = quote(os.environ.get("SERVING_DB_PASSWORD", ""), safe="")
        host = os.environ.get("AGENT_DATABASE_HOST", "localhost")
        url = f"postgresql://serving:{password}@{host}:5432/serving"
        lake = lake_settings(
            host,
            os.environ.get("LAKE_READER_DB_PASSWORD", ""),
            os.environ.get("LAKE_READER_STORAGE_PASSWORD", ""),
            os.environ.get("AGENT_STORAGE_ENDPOINT", "localhost:9000"),
        )
        return cls.model_validate({"database_url": url, "lake": lake, **given})


@dataclass(frozen=True)
class Context:
    settings: Settings
    warehouse: Warehouse
    lake: Lake
    results: ResultsByChat
    sessions: Sessions
    decisions: DecisionLog
    chats: ChatHistory
    live: LiveAnswers

    @classmethod
    def from_settings(cls, settings: Settings) -> "Context":
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        sessions = Sessions(settings.data_dir / "sessions.json")
        return cls(
            settings=settings,
            warehouse=Warehouse(settings.database_url, settings.max_rows, settings.timeout_s),
            lake=Lake(settings.lake, settings.timezone, settings.max_rows, settings.timeout_s),
            results=ResultsByChat(),
            sessions=sessions,
            decisions=DecisionLog(settings.data_dir / "decisions.jsonl"),
            chats=ChatHistory(sessions, settings.data_dir / "chats"),
            live=LiveAnswers(),
        )


@functools.cache
def shared() -> Context:
    """The process's one context, built on first use."""
    return Context.from_settings(Settings.from_environment())
