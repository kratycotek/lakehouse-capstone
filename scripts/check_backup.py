"""Read a backup completely, inside the container that check_backup.sh starts. It never sees the running lakehouse."""

import os
from pathlib import Path

import duckdb
from pyiceberg.catalog.noop import NoopCatalog
from pyiceberg.io import InputFile
from pyiceberg.io.pyarrow import PyArrowFileIO
from pyiceberg.serializers import FromInputFile
from pyiceberg.table import StaticTable
from pyiceberg.table.metadata import TableMetadata

FILES = Path("/backup/storage")


class SavedFiles(PyArrowFileIO):
    """Looks for the files of the running storage in the backup."""

    def new_input(self, location: str) -> InputFile:
        return super().new_input(saved(location))


def saved(location: str) -> str:
    return location.replace("s3://", f"{FILES}/")


def check_ducklake(con: duckdb.DuckDBPyConnection, layer: str) -> None:
    con.execute(f"""
        ATTACH 'ducklake:postgres:dbname=ducklake_{layer} host=127.0.0.1 user=postgres password=check' AS {layer}
        (DATA_PATH '{FILES}/{layer}/', OVERRIDE_DATA_PATH true, READ_ONLY)""")
    tables = con.execute(
        "SELECT table_name FROM duckdb_tables() WHERE database_name = ? AND schema_name = 'ga' ORDER BY 1",
        [layer],
    ).fetchall()
    for (table,) in tables:  # hash() reads every column, so a missing or broken file fails here
        con.execute(f"SELECT bit_xor(hash(t)) FROM {layer}.ga.{table} AS t").fetchone()
    print(f"{layer}: {len(tables)} tables read completely")


def check_bronze() -> None:
    io = SavedFiles()
    newest: dict[str, tuple[int, str, TableMetadata]] = {}
    for path in map(str, (FILES / "bronze").rglob("*.metadata.json")):
        metadata = FromInputFile.table_metadata(io.new_input(path))
        table = str(metadata.table_uuid)
        if table not in newest or metadata.last_updated_ms > newest[table][0]:
            newest[table] = (metadata.last_updated_ms, path, metadata)
    for _, path, metadata in newest.values():
        table = StaticTable(("ga", "backup"), metadata, path, io, NoopCatalog("backup"))
        files = [task.file for task in table.scan().plan_files()]
        for file in files:
            size = os.path.getsize(saved(file.file_path))
            if size != file.file_size_in_bytes:
                raise SystemExit(f"bronze: {file.file_path} has {size} bytes, not {file.file_size_in_bytes}")
        rows = sum(file.record_count for file in files)
        print(f"bronze: {len(files)} files with {rows:,} rows, all there")


if __name__ == "__main__":
    con = duckdb.connect()
    for extension in ("ducklake", "postgres"):
        con.load_extension(extension)
    for layer in ("silver", "gold"):
        check_ducklake(con, layer)
    check_bronze()
    visits, orders, revenue, days = con.execute(
        "SELECT count(*), sum(transactions), sum(revenue_usd), count(DISTINCT session_date) FROM gold.ga.fct_sessions"
    ).fetchone()
    print(f"Restored gold: {visits:,} visits, {orders:,} orders, ${revenue:,}, {days} days")
