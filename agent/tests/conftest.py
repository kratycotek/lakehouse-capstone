"""A small gold: a real DuckLake with two versions, and the PostgreSQL that says which one was released."""

import asyncio
import datetime as dt
from collections.abc import Iterator
from pathlib import Path
from typing import NamedTuple, override
from urllib.parse import parse_qs, urlparse

import duckdb
import psycopg
import pytest
from pgserver.postgres_server import get_server

from analyst.catalog import Catalog, read_catalog
from analyst.lake import Held, Lake, LakeSettings
from analyst.semantic.model import SemanticModel, read_model
from analyst.warehouse import Warehouse

OSSIE = Path(__file__).parents[2] / "semantic" / "ga_analytics.ossie.yaml"
TYPES = {
    "Integer": "BIGINT",
    "String": "VARCHAR",
    "Decimal": "DECIMAL(18, 2)",
    "Date": "DATE",
    "Boolean": "BOOLEAN",
}
NEWER_COLUMN = "is_bounce"
VISIT = """INSERT INTO gold.ga.fct_sessions
    (session_key, session_date, visitor_id, channel_key, device_key, visits, transactions, revenue_usd, has_purchase, pageviews)
    VALUES """
FIRST = f"""
    INSERT INTO gold.ga.dim_channel (channel_key, channel) VALUES (1, 'Direct'), (2, 'Organic Search');
    INSERT INTO gold.ga.dim_device (device_key, device_category) VALUES (1, 'desktop');
    INSERT INTO gold.ga.dim_date (date_day, month_start, month) SELECT day, date_trunc('month', day), month(day)
        FROM (SELECT unnest(generate_series(DATE '2016-11-01', DATE '2017-02-28', INTERVAL 1 DAY)) AS day);
    INSERT INTO gold.ga.agg_product_daily (session_date, product_sku, product_views) VALUES ('2017-01-01', 'A', 1);
    {VISIT} (2, '2017-01-01', 'a', 1, 1, 1, 1, 15, true, 12)"""
SECOND = f"""
    ALTER TABLE gold.ga.fct_sessions ADD COLUMN {NEWER_COLUMN} BOOLEAN;
    DELETE FROM gold.ga.fct_sessions;
    {VISIT}
        (1, '2016-11-01', 'a', 1, 1, 1, 0, 0, false, 1),
        (2, '2017-01-01', 'a', 1, 1, 1, 2, 30, true, 12),
        (3, '2017-01-31', 'a', 2, 1, 1, 0, 0, false, 3),
        (4, '2017-02-01', 'b', 2, 1, 1, 1, 99, true, 20),
        (5, '2017-02-28', 'c', 2, 1, 1, 0, 0, false, 1)"""


class Gold(NamedTuple):
    lake: Lake
    settings: LakeSettings
    first: dt.datetime
    """A moment when gold held one visit in January, with one order less than now."""
    released: int


@pytest.fixture(scope="session")
def admin_url(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    server = get_server(tmp_path_factory.mktemp("postgres"))
    url: str = server.get_uri()
    with psycopg.connect(url, autocommit=True) as con:
        _ = con.execute("CREATE ROLE reader LOGIN; CREATE ROLE lake_reader LOGIN")
        _ = con.execute("CREATE DATABASE ducklake_gold")
    yield url
    server.cleanup()


@pytest.fixture(scope="session")
def gold(admin_url: str, tmp_path_factory: pytest.TempPathFactory) -> Gold:
    host = parse_qs(urlparse(admin_url).query)["host"][0]
    files = tmp_path_factory.mktemp("gold")
    model = read_model(OSSIE.read_text())
    first, released = _write_gold(host, files, model)
    with psycopg.connect(_database(admin_url, "ducklake_gold"), autocommit=True) as con:
        _ = con.execute(
            "GRANT USAGE ON SCHEMA public TO lake_reader; GRANT SELECT ON ALL TABLES IN SCHEMA public TO lake_reader"
        )
    with psycopg.connect(admin_url, autocommit=True) as con:
        _ = con.execute("CREATE SCHEMA serving; GRANT USAGE ON SCHEMA serving TO reader")
        _ = con.execute(
            "CREATE TABLE serving.release (gold_version bigint, published_at timestamptz, ossie_file text)"
        )
        _ = con.execute("INSERT INTO serving.release VALUES (%s, now(), %s)", [released, OSSIE.read_text()])
        _ = con.execute("GRANT SELECT ON serving.release TO reader")
    settings = LakeSettings(host=host, password="x", storage_password="x", files=f"{files}/")
    return Gold(Lake(settings, "Asia/Kathmandu", max_rows=50, timeout_s=10), settings, first, released)


def _write_gold(host: str, files: Path, model: SemanticModel) -> tuple[dt.datetime, int]:
    con = duckdb.connect()
    for extension in ("ducklake", "postgres"):
        con.load_extension(extension)
    _ = con.execute(
        f"ATTACH 'ducklake:postgres:dbname=ducklake_gold host={host} user=postgres' AS gold (DATA_PATH '{files}/')"
    )
    _ = con.execute("CREATE SCHEMA gold.ga")
    for dataset in model.datasets.values():
        columns = ", ".join(
            f"{field.name} {TYPES[field.datatype]}" for field in dataset.fields if field.name != NEWER_COLUMN
        )
        _ = con.execute(f"CREATE TABLE gold.{dataset.source} ({columns})")
    _ = con.execute(FIRST)
    [first] = con.execute("SELECT now()").fetchone() or [None]
    _ = con.execute(f"BEGIN; {SECOND}; COMMIT")
    [released] = con.execute("SELECT max(snapshot_id) FROM ducklake_snapshots('gold')").fetchone() or [0]
    con.close()
    assert isinstance(first, dt.datetime) and isinstance(released, int)
    return first, released


def _database(url: str, name: str) -> str:
    return url.replace("/postgres?", f"/{name}?")


class CompleteLake(Lake):
    """The few visits of the test data stand for all days. Only test_time_travel.py looks at the gaps."""

    @override
    async def held(self, version: int, model: SemanticModel) -> Held:
        held = await super().held(version, model)
        days = frozenset(held.period.start + dt.timedelta(days=n) for n in range(held.period.days))
        return held._replace(days=days)


@pytest.fixture(scope="session")
def lake(gold: Gold) -> Lake:
    return CompleteLake(gold.settings, "Asia/Kathmandu", max_rows=50, timeout_s=10)


@pytest.fixture
def lake_url(admin_url: str) -> str:
    return _database(admin_url, "ducklake_gold").replace("postgres:@", "lake_reader:@")


@pytest.fixture
def reader_url(admin_url: str, gold: Gold) -> str:
    assert gold.released
    return admin_url.replace("postgres:@", "reader:@")


@pytest.fixture
def catalog(reader_url: str, lake: Lake) -> Catalog:
    return asyncio.run(read_catalog(Warehouse(reader_url, max_rows=50, timeout_s=1), lake))
