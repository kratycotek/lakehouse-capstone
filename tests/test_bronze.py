"""Bronze rules, tested on a local Iceberg catalog: no Docker and no BigQuery."""

import datetime as dt

import pyarrow as pa
import pytest
from pyiceberg.catalog.sql import SqlCatalog

from lakehouse.bronze import audit, load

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

    monkeypatch.setattr(load, "get_catalog", lambda: catalog)
    monkeypatch.setattr(load, "extract_day", extract)
    monkeypatch.setattr(load, "count_source_rows", lambda day: rows[day])
    rows["catalog"] = catalog
    return rows


def stored(source, day):
    return load.count_day(source["catalog"].load_table(load.SESSIONS), day)


def statuses(source):
    return sorted(source["catalog"].load_table(audit.AUDIT).scan().to_arrow()["status"].to_pylist())


def test_rerun_replaces_only_that_day(source):
    source[DAY], source[NEXT_DAY] = 5, 7
    load.load_day(DAY)
    load.load_day(NEXT_DAY)
    source[DAY] = 4
    assert load.load_day(DAY) == 4
    assert (stored(source, DAY), stored(source, NEXT_DAY)) == (4, 7)


def test_empty_day_succeeds(source):
    source[DAY] = 0
    assert load.load_day(DAY) == 0
    assert statuses(source) == ["ok"]


def test_day_that_becomes_empty_keeps_its_rows_and_fails(source):
    source[DAY] = 5
    load.load_day(DAY)
    source[DAY] = 0
    with pytest.raises(RuntimeError, match="0 rows but bronze has 5"):
        load.load_day(DAY)
    assert stored(source, DAY) == 5
    assert statuses(source) == ["mismatch", "ok"]


def test_a_short_load_never_replaces_a_good_day(source, monkeypatch):
    source[DAY] = 5
    load.load_day(DAY)
    before = source["catalog"].load_table(load.SESSIONS).current_snapshot().snapshot_id
    monkeypatch.setattr(load, "count_source_rows", lambda day: 5)
    source[DAY] = 3
    with pytest.raises(RuntimeError, match="5 rows but 3 arrived. Bronze was not changed"):
        load.load_day(DAY)
    table = source["catalog"].load_table(load.SESSIONS)
    assert (stored(source, DAY), table.current_snapshot().snapshot_id) == (5, before)
    assert statuses(source) == ["ok", "rejected"]


def test_rows_of_another_day_are_refused(source, monkeypatch):
    source[DAY] = 5
    extract = load.extract_day
    source[NEXT_DAY] = 5
    monkeypatch.setattr(load, "extract_day", lambda day: extract(NEXT_DAY))
    with pytest.raises(RuntimeError, match="rows of other days"):
        load.load_day(DAY)


def test_an_older_version_can_still_be_read(source):
    source[DAY] = 5
    load.load_day(DAY)
    older = source["catalog"].load_table(load.SESSIONS).current_snapshot().snapshot_id
    source[DAY] = 4
    load.load_day(DAY)
    table = source["catalog"].load_table(load.SESSIONS)
    assert table.scan(snapshot_id=older).to_arrow().num_rows == 5
    assert table.scan().to_arrow().num_rows == 4


def test_a_new_source_column_is_added_and_old_rows_stay_readable(source, monkeypatch):
    source[DAY] = source[NEXT_DAY] = 2
    load.load_day(DAY)
    extract = load.extract_day
    monkeypatch.setattr(
        load, "extract_day", lambda day: extract(day).append_column("newColumn", pa.array(["x"] * 2))
    )
    load.load_day(NEXT_DAY)
    rows = source["catalog"].load_table(load.SESSIONS).scan().to_arrow().sort_by("date")
    assert rows["newColumn"].to_pylist() == [None, None, "x", "x"]
