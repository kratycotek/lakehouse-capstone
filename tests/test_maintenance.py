"""Cleaning bronze, tested on a local Iceberg catalog. DuckLake's own cleaning functions are not tested here."""

import datetime as dt

import pyarrow as pa
import pytest
from pyiceberg.catalog.sql import SqlCatalog

from lakehouse import maintenance
from lakehouse.bronze import audit, load

DAYS = [dt.date(2016, 11, 28) + dt.timedelta(days=n) for n in range(9)]  # 3 days in November, 6 in December
NOW = dt.datetime.now(dt.UTC)
MUCH_LATER = NOW + dt.timedelta(days=30)


@pytest.fixture
def catalog(monkeypatch, tmp_path):
    """Nine loaded days with ten rows each."""
    catalog = SqlCatalog("test", uri=f"sqlite:///{tmp_path}/c.db", warehouse=f"file://{tmp_path}")

    def extract(day):
        return pa.table({"visitId": pa.array(range(10), pa.int64()), "date": [f"{day:%Y%m%d}"] * 10})

    monkeypatch.setattr(load, "extract_day", extract)
    monkeypatch.setattr(load, "count_source_rows", lambda day: 10)
    for module in (load, maintenance):
        monkeypatch.setattr(module, "get_catalog", lambda: catalog)
    for day in DAYS:
        load.load_day(day)
    return catalog


def sessions(catalog):
    return catalog.load_table(load.SESSIONS)


def content(catalog):
    rows = sessions(catalog).scan().to_arrow().select(["date", "visitId", "_batch_id"]).to_pylist()
    return sorted(rows, key=lambda row: (row["date"], row["visitId"]))


def files_on_disk(catalog):
    return set(maintenance.list_files(sessions(catalog))[0])


def test_merging_keeps_every_row_and_its_batch_id(catalog):
    before = content(catalog)
    result = maintenance.merge_bronze()
    assert content(catalog) == before
    # December's 6 files became 1. November has only 3, which is not worth rewriting.
    assert (result[load.SESSIONS]["files_before"], result[load.SESSIONS]["files_after"]) == (9, 4)
    assert (result[audit.AUDIT]["files_before"], result[audit.AUDIT]["files_after"]) == (9, 1)


def test_merging_again_changes_nothing(catalog):
    maintenance.merge_bronze()
    version = sessions(catalog).current_snapshot().snapshot_id
    maintenance.merge_bronze()
    assert sessions(catalog).current_snapshot().snapshot_id == version


def test_a_day_can_still_be_reloaded_after_merging(catalog):
    maintenance.merge_bronze()
    load.load_day(DAYS[-1])
    assert len(content(catalog)) == 90


def test_recent_versions_and_their_files_stay(catalog):
    maintenance.merge_bronze()
    versions, files = len(sessions(catalog).snapshots()), files_on_disk(catalog)
    maintenance.expire_bronze(NOW)
    maintenance.clean_bronze(NOW)
    assert len(sessions(catalog).snapshots()) == versions
    assert files <= files_on_disk(catalog)


def test_files_of_expired_versions_are_deleted_and_the_data_stays(catalog):
    before = content(catalog)
    maintenance.merge_bronze()
    maintenance.expire_bronze(MUCH_LATER)
    result = maintenance.clean_bronze(MUCH_LATER)
    assert len(sessions(catalog).snapshots()) == 1
    assert result[load.SESSIONS]["files_deleted"] > 0
    assert content(catalog) == before
    assert len([file for file in files_on_disk(catalog) if file.endswith(".parquet")]) == 4


def test_nothing_is_deleted_if_a_needed_file_is_not_found(catalog, monkeypatch):
    files = files_on_disk(catalog)
    real = maintenance.list_files

    def other_names(table):
        found, folder = real(table)
        return {path.replace("file://", "s3a://"): info for path, info in found.items()}, folder

    monkeypatch.setattr(maintenance, "list_files", other_names)
    with pytest.raises(RuntimeError, match="nothing was deleted"):
        maintenance.clean_bronze(MUCH_LATER)
    monkeypatch.undo()
    assert set(real(catalog.load_table(load.SESSIONS))[0]) == files


def test_a_table_without_any_row_yet_can_be_cleaned(monkeypatch, tmp_path):
    empty = SqlCatalog("test", uri=f"sqlite:///{tmp_path}/c.db", warehouse=f"file://{tmp_path}")
    monkeypatch.setattr(load, "extract_day", lambda day: pa.table({"date": pa.array([], pa.string())}))
    monkeypatch.setattr(load, "count_source_rows", lambda day: 0)
    for module in (load, maintenance):
        monkeypatch.setattr(module, "get_catalog", lambda: empty)
    load.load_day(DAYS[0])
    assert maintenance.merge_bronze()[load.SESSIONS] == {"files_before": 0, "files_after": 0, "rows": 0}
