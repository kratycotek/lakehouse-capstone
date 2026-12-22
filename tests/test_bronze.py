"""Bronze rules, tested on a local Iceberg catalog: no Docker and no BigQuery."""

import datetime as dt

import pyarrow as pa
import pytest
from pyiceberg.catalog.sql import SqlCatalog

from lakehouse import bronze

DAY = dt.date(2016, 12, 1)
NEXT_DAY = dt.date(2016, 12, 2)


@pytest.fixture
def source(monkeypatch, tmp_path):
    """A fake BigQuery: set source[day] to the number of rows it should return."""
    rows: dict[dt.date, int] = {}
    catalog = SqlCatalog("test", uri=f"sqlite:///{tmp_path}/c.db", warehouse=f"file://{tmp_path}")

    def extract(day):
        n = rows[day]
        columns = {
            "visitId": pa.array(range(n), pa.int64()),
            "date": pa.array([f"{day:%Y%m%d}"] * n, pa.string()),
        }
        return pa.table(columns)

    monkeypatch.setattr(bronze, "get_catalog", lambda: catalog)
    monkeypatch.setattr(bronze, "extract_day", extract)
    monkeypatch.setattr(bronze, "count_source_rows", lambda day: rows[day])
    rows["catalog"] = catalog
    return rows


def stored(source, day):
    return bronze.count_day(source["catalog"].load_table(bronze.SESSIONS), day)


def statuses(source):
    return sorted(source["catalog"].load_table(bronze.AUDIT).scan().to_arrow()["status"].to_pylist())


def test_rerun_replaces_only_that_day(source):
    source[DAY], source[NEXT_DAY] = 5, 7
    bronze.load_day(DAY)
    bronze.load_day(NEXT_DAY)
    source[DAY] = 4
    assert bronze.load_day(DAY) == 4
    assert (stored(source, DAY), stored(source, NEXT_DAY)) == (4, 7)


def test_empty_day_succeeds(source):
    source[DAY] = 0
    assert bronze.load_day(DAY) == 0
    assert statuses(source) == ["ok"]


def test_day_that_becomes_empty_keeps_its_rows_and_fails(source):
    source[DAY] = 5
    bronze.load_day(DAY)
    source[DAY] = 0
    with pytest.raises(RuntimeError, match="0 rows but bronze has 5"):
        bronze.load_day(DAY)
    assert stored(source, DAY) == 5
    assert statuses(source) == ["mismatch", "ok"]
