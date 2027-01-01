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
        ("received_rows", pa.int64()),
        ("loaded_rows", pa.int64()),
        ("status", pa.string()),
        ("recorded_at", pa.timestamp("us", tz="UTC")),
    ]
)


def record_audit(
    catalog: Catalog, batch_id: str, day: dt.date, source: int, received: int, loaded: int
) -> None:
    """Write down what BigQuery has, what arrived, and what this load stored. A rejected load stored nothing."""
    rejected = received > 0 and loaded == 0
    row = {
        "batch_id": batch_id,
        "day": day,
        "source_rows": source,
        "received_rows": received,
        "loaded_rows": loaded,
        "status": "rejected" if rejected else "ok" if source == loaded else "mismatch",
        "recorded_at": dt.datetime.now(dt.UTC),
    }
    table = catalog.create_table_if_not_exists(AUDIT, schema=AUDIT_SCHEMA)
    with table.update_schema() as update:
        update.union_by_name(AUDIT_SCHEMA)  # logs from before 31 December 2026 have no received_rows
    table = catalog.load_table(AUDIT)
    table.append(pa.Table.from_pylist([row], schema=AUDIT_SCHEMA))
