import pytest


@pytest.fixture(autouse=True)
def default_period(monkeypatch):
    """The period of .env.example."""
    monkeypatch.setenv("FIRST_DAY", "2016-11-01")
    monkeypatch.setenv("LAST_DAY", "2017-02-28")
