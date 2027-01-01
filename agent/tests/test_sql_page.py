"""The SQL on the page must be the exact text that ran. Runs the page's own JavaScript in Node."""

import asyncio
import html
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from pydantic import TypeAdapter
from pydantic_core import to_json

from analyst.catalog import Catalog
from analyst.guard.sql import check_sql
from analyst.lake import Lake
from analyst.semantic.compiler import Side
from analyst.semantic.request import MetricRequest, Period
from analyst.tools.list_versions import list_versions
from analyst.tools.query_metric import query_metric

SCRIPT = Path(__file__).parents[1] / "app" / "static" / "sql.js"
COLUMNS = {"fct_sessions.revenue_usd": {"type": "Decimal", "meaning": 'Google\'s "total"'}}
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")


def shown(sql: str) -> str:
    """The HTML that the page draws for this SQL."""
    run = f"""
        const {{ sqlHtml }} = require({to_json(str(SCRIPT)).decode()});
        const escape = (s) => s.replace(/[&<>"']/g, (c) => `&#${{c.charCodeAt(0)}};`);
        console.log(JSON.stringify(sqlHtml({to_json(sql).decode()}, {to_json(COLUMNS).decode()}, escape)));"""
    done = subprocess.run(["node", "-e", run], capture_output=True, text=True, check=True)
    return TypeAdapter(str).validate_json(done.stdout)


def text_of(drawn: str) -> str:
    """What is left without the colours and the type hints, which can't be selected either."""
    return html.unescape(re.sub(r"<[^>]+>", "", re.sub(r'<span class="sql-hint".*?</span>', "", drawn)))


def test_a_column_shows_its_type_once_and_its_meaning_on_hover():
    drawn = shown("SELECT MAX(fct_sessions.revenue_usd), MIN(fct_sessions.revenue_usd) FROM fct_sessions")
    assert drawn.count(">DECIMAL</span>") == 1
    assert drawn.count('title="DECIMAL · Google&#39;s &#34;total&#34;"') == 2


def test_a_value_can_not_become_html():
    drawn = shown("SELECT '<img src=x onerror=alert(1)>' AS \"<b>\" FROM t")
    assert "<img" not in drawn and "<b>" not in drawn


def test_every_kind_of_query_is_shown_exactly(catalog: Catalog, lake: Lake):
    january = Period.model_validate({"start": "2017-01-01", "end": "2017-01-31"})
    form = {
        "metrics": ["revenue", "conversion_rate"],
        "period": january,
        "dimensions": ["dim_channel.channel"],
    }
    february = {"start": "2016-12-01", "end": "2016-12-31"}
    requests = [form, form | {"compare_with": february}, form | {"metrics": ["average_order_value_mom_pct"]}]
    queries = [
        asyncio.run(query_metric(MetricRequest.model_validate(request), catalog, lake)).sql
        for request in requests
    ]
    free = "WITH v AS (SELECT * FROM fct_sessions WHERE pageviews > 10) SELECT count(*), 'it''s  two  spaces' FROM v"
    queries.append(check_sql(free, catalog.model, Side(january, 1)).sql)
    queries.append(asyncio.run(list_versions(catalog, lake)).sql)
    for sql in queries:
        assert text_of(shown(sql)) == sql
