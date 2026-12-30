"""A small real PostgreSQL with a handful of visits, and the Ossie file of this repository."""

import asyncio
from collections.abc import Iterator
from pathlib import Path

import pgserver
import psycopg
import pytest

from analyst.semantic.catalog import Catalog, read_catalog
from analyst.semantic.model import read_model
from analyst.warehouse import Warehouse

OSSIE = Path(__file__).parents[2] / "semantic" / "ga_analytics.ossie.yaml"
TYPES = {
    "Integer": "bigint",
    "String": "text",
    "Decimal": "numeric(18,2)",
    "Date": "date",
    "Boolean": "boolean",
}
VISITS = """
    INSERT INTO serving.dim_channel (channel_key, channel) VALUES (1, 'Direct'), (2, 'Organic Search');
    INSERT INTO serving.dim_device (device_key, device_category) VALUES (1, 'desktop');
    INSERT INTO serving.dim_date (date_day) SELECT generate_series('2016-11-01'::date, '2017-02-28', '1 day');
    INSERT INTO serving.fct_sessions
        (session_key, session_date, visitor_id, channel_key, device_key, visits, transactions, revenue_usd,
         has_purchase, pageviews) VALUES
        (1, '2016-11-01', 'a', 1, 1, 1, 0, 0, false, 1),
        (2, '2017-01-01', 'a', 1, 1, 1, 2, 30, true, 12),
        (3, '2017-01-31', 'a', 2, 1, 1, 0, 0, false, 3),
        (4, '2017-02-01', 'b', 2, 1, 1, 1, 99, true, 20),
        (5, '2017-02-28', 'c', 2, 1, 1, 0, 0, false, 1);
"""


@pytest.fixture(scope="session")
def admin_url(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    ossie = OSSIE.read_text()
    server = pgserver.get_server(  # pyright: ignore[reportPrivateImportUsage]
        tmp_path_factory.mktemp("postgres")
    )
    url: str = server.get_uri()
    with psycopg.connect(url, autocommit=True) as con:
        _ = con.execute(
            "CREATE SCHEMA serving; CREATE ROLE reader LOGIN; CREATE TABLE public.secret (word text)"
        )
        for dataset in read_model(ossie).datasets.values():
            columns = ", ".join(f"{field.name} {TYPES[field.datatype]}" for field in dataset.fields)
            _ = con.execute(f"CREATE TABLE serving.{dataset.name} ({columns})".encode())
        _ = con.execute(VISITS.encode())
        _ = con.execute(
            "CREATE TABLE serving.release (gold_version bigint, published_at timestamptz, ossie_file text)"
        )
        _ = con.execute("INSERT INTO serving.release VALUES (7, now(), %s)", [ossie])
        _ = con.execute(
            "GRANT USAGE ON SCHEMA serving TO reader; GRANT SELECT ON ALL TABLES IN SCHEMA serving TO reader"
        )
    yield url
    server.cleanup()


@pytest.fixture
def reader_url(admin_url: str) -> str:
    return admin_url.replace("postgres:@", "reader:@")


@pytest.fixture
def warehouse(reader_url: str) -> Warehouse:
    return Warehouse(reader_url, max_rows=50, timeout_s=1)


@pytest.fixture
def catalog(warehouse: Warehouse) -> Catalog:
    return asyncio.run(read_catalog(warehouse))
