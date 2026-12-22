"""Record the result of every bronze load, so mismatches can be traced later."""

import datetime as dt

import pyarrow as pa
from pyiceberg.catalog import Catalog

AUDIT = "ga.load_audit"

AUDIT_SCHEMA = pa.schema(
    [
        ("batch_id", pa.string()),
        ("day", pa.date32()),
        ("source_rows", pa.int64()),
        ("loaded_rows", pa.int64()),
        ("status", pa.string()),
        ("recorded_at", pa.timestamp("us", tz="UTC")),
    ]
)


def record_audit(catalog: Catalog, batch_id: str, day: dt.date, source_rows: int, loaded_rows: int) -> None:
    row = {
        "batch_id": batch_id,
        "day": day,
        "source_rows": source_rows,
        "loaded_rows": loaded_rows,
        "status": "ok" if source_rows == loaded_rows else "mismatch",
        "recorded_at": dt.datetime.now(dt.UTC),
    }
    table = catalog.create_table_if_not_exists(AUDIT, schema=AUDIT_SCHEMA)
    table.append(pa.Table.from_pylist([row], schema=AUDIT_SCHEMA))
