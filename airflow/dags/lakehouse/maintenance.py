"""Weekly cleaning: merge small files, forget old versions, delete the files that nothing needs anymore.

Bronze is Iceberg, silver and gold are DuckLake. DuckLake can do all three steps itself. For Iceberg, PyIceberg only
forgets versions, so merging and deleting are written here.
"""

import datetime as dt
import logging

import pyarrow as pa
from pyarrow import fs
from pyiceberg.expressions import AlwaysTrue, And, EqualTo, GreaterThanOrEqual, LessThanOrEqual
from pyiceberg.table import Table

from lakehouse.bronze.audit import AUDIT
from lakehouse.bronze.load import SESSIONS
from lakehouse.catalog import get_catalog
from lakehouse.lake import connect

log = logging.getLogger(__name__)

KEEP_VERSIONS = dt.timedelta(days=14)
KEEP_FILES = dt.timedelta(
    days=1
)  # a query or a load that is still running may need a file nothing else needs
MIN_FILES = 5  # fewer files than this are not worth rewriting
ROWS_PER_BLOCK = 10_000  # a reader that needs one day can skip the other blocks of the month


# ---- Bronze (Iceberg) ----


def merge_bronze() -> dict:
    catalog = get_catalog()
    result = {}
    for name, merge in ((SESSIONS, merge_months), (AUDIT, merge_all)):
        table = catalog.load_table(name)
        files, rows = count_files(table), count_rows(table)
        merge(table)
        table = catalog.load_table(name)
        if count_rows(table) != rows:
            raise RuntimeError(
                f"{name} had {rows} rows and now has {count_rows(table)}. Nothing was deleted."
            )
        result[name] = {"files_before": files, "files_after": count_files(table), "rows": rows}
    log.info("Merged: %s", result)
    return result


def merge_months(table: Table) -> None:
    """Rewrite each month that has many files. One month at a time, because a month needs up to 2 GB of memory.

    The rows keep their batch ID, so silver doesn't see a change.
    """
    table = with_small_blocks(table)
    days_per_file: dict[int, list] = {}
    for task in table.scan().plan_files():
        days_per_file.setdefault(task.file.partition[0], []).append(task.file)
    for month, files in sorted(days_per_file.items()):
        if len(files) < MIN_FILES:
            continue
        first = dt.date(1970 + month // 12, month % 12 + 1, 1)  # Iceberg counts months from January 1970
        last = (first + dt.timedelta(days=31)).replace(day=1) - dt.timedelta(days=1)
        # Day by day, so the rows of one day stay together.
        days = [first + dt.timedelta(days=n) for n in range(last.day)]
        parts = [table.scan(row_filter=EqualTo("date", day)).to_arrow() for day in days]
        data = pa.concat_tables([part for part in parts if part.num_rows > 0])
        expected = sum(file.record_count for file in files)
        if data.num_rows != expected:
            raise RuntimeError(
                f"{first:%Y-%m}: read {data.num_rows} of {expected} rows. Nothing was changed."
            )
        # Fails if someone else changed the table since we read it, so no load can get lost.
        month_filter = And(GreaterThanOrEqual("date", first), LessThanOrEqual("date", last))
        table.overwrite(data, overwrite_filter=month_filter)


def merge_all(table: Table) -> None:
    if count_files(table) >= MIN_FILES:
        table.overwrite(table.scan().to_arrow(), overwrite_filter=AlwaysTrue())


def with_small_blocks(table: Table) -> Table:
    setting = {"write.parquet.row-group-limit": str(ROWS_PER_BLOCK)}
    if not setting.items() <= table.properties.items():
        table.transaction().set_properties(setting).commit_transaction()
    return table.refresh()


def count_files(table: Table) -> int:
    snapshot = table.current_snapshot()  # none before the first row is written
    return int(snapshot.summary["total-data-files"]) if snapshot else 0


def count_rows(table: Table) -> int:
    snapshot = table.current_snapshot()
    return int(snapshot.summary["total-records"]) if snapshot else 0


def expire_bronze(now: dt.datetime) -> dict:
    """Forget old versions. The current version always stays."""
    catalog = get_catalog()
    result = {}
    for name in (SESSIONS, AUDIT):
        table = catalog.load_table(name)
        before = len(table.snapshots())
        table.maintenance.expire_snapshots().older_than(now - KEEP_VERSIONS).commit()
        result[name] = {
            "versions_before": before,
            "versions_after": len(catalog.load_table(name).snapshots()),
        }
    log.info("Expired: %s", result)
    return result


def clean_bronze(now: dt.datetime) -> dict:
    catalog = get_catalog()
    result = {name: delete_unused_files(catalog.load_table(name), now) for name in (SESSIONS, AUDIT)}
    log.info("Deleted: %s", result)
    return result


def delete_unused_files(table: Table, now: dt.datetime) -> dict:
    """Delete the files in this table's folder that no version uses, if they are older than KEEP_FILES."""
    needed = needed_files(table)
    files, folder = list_files(table)
    # If a file we need isn't in the list, we compare the wrong names, and everything would look unused.
    if missing := needed - files.keys():
        raise RuntimeError(
            f"{len(missing)} needed file(s) not found, so nothing was deleted: {sorted(missing)[:3]}"
        )
    unused = [path for path, info in files.items() if path not in needed and info.mtime < now - KEEP_FILES]
    for path in unused:
        table.io.delete(path)
    size = sum(files[path].size for path in unused)
    log.info("%s: %s of %s files deleted from %s", table.name(), len(unused), len(files), folder)
    return {
        "files_deleted": len(unused),
        "mb_deleted": round(size / 1e6, 1),
        "files_kept": len(files) - len(unused),
    }


def needed_files(table: Table) -> set[str]:
    """Return every file that the current version or an older one that we keep refers to."""
    needed = {table.metadata_location, *(entry.metadata_file for entry in table.metadata.metadata_log)}
    manifests = {}
    for snapshot in table.snapshots():
        needed.add(snapshot.manifest_list)
        manifests.update({manifest.manifest_path: manifest for manifest in snapshot.manifests(table.io)})
    for path, manifest in manifests.items():
        needed.add(path)
        needed.update(
            e.data_file.file_path for e in manifest.fetch_manifest_entry(table.io, discard_deleted=True)
        )
    return needed


def list_files(table: Table) -> tuple[dict[str, fs.FileInfo], str]:
    scheme, _, folder = table.location().partition("://")
    storage = table.io.fs_by_scheme(scheme, folder.split("/")[0])
    found = storage.get_file_info(fs.FileSelector(folder, recursive=True))
    return {f"{scheme}://{info.path}": info for info in found if info.is_file}, folder


# ---- Silver and gold (DuckLake) ----


def merge_lake(layer: str) -> dict:
    con = connect()
    before = lake_tables(con, layer)
    # Reloading a day only marks its old rows as removed. DuckLake doesn't merge such files until they are rewritten.
    con.execute(f"CALL ducklake_rewrite_data_files('{layer}', delete_threshold => 0)")
    con.execute(f"CALL ducklake_merge_adjacent_files('{layer}')")
    after = lake_tables(con, layer)
    if changed := [name for name in before if before[name][1] != after[name][1]]:
        raise RuntimeError(f"The number of rows changed in {changed}. Nothing was deleted.")
    result = {
        "files_before": sum(files for files, _ in before.values()),
        "files_after": sum(files for files, _ in after.values()),
    }
    log.info("Merged %s: %s", layer, result)
    return result


def lake_tables(con, layer: str) -> dict[str, tuple[int, int]]:
    """Return the number of files and rows of every published table."""
    names = con.execute(
        "SELECT table_name FROM duckdb_tables() WHERE database_name = ? AND schema_name = 'ga' ORDER BY 1",
        [layer],
    ).fetchall()
    result = {}
    for (name,) in names:
        files = con.execute(
            f"SELECT count(*) FROM ducklake_list_files('{layer}', '{name}', schema => 'ga')"
        ).fetchone()
        rows = con.execute(f"SELECT count(*) FROM {layer}.ga.{name}").fetchone()
        result[name] = (files[0], rows[0])
    return result


def expire_lake(layer: str, now: dt.datetime) -> dict:
    """Forget old versions. DuckLake always keeps the current one."""
    con = connect()
    expired = con.execute(
        f"CALL ducklake_expire_snapshots('{layer}', older_than => TIMESTAMPTZ '{now - KEEP_VERSIONS}')"
    ).fetchall()
    log.info("%s: %s version(s) expired", layer, len(expired))
    return {"versions_expired": len(expired)}


def clean_lake(layer: str, now: dt.datetime) -> dict:
    """Delete the files that merging and expiring left behind, and files of loads that never finished."""
    con = connect()
    limit = f"older_than => TIMESTAMPTZ '{now - KEEP_FILES}'"
    old = con.execute(f"CALL ducklake_cleanup_old_files('{layer}', {limit})").fetchall()
    lost = con.execute(f"CALL ducklake_delete_orphaned_files('{layer}', {limit})").fetchall()
    log.info("%s: %s old and %s unfinished file(s) deleted", layer, len(old), len(lost))
    return {"files_deleted": len(old) + len(lost)}
