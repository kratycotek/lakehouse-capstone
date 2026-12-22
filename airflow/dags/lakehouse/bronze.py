"""Write one day of sessions to the Iceberg bronze table and record the result."""

import datetime as dt
import uuid

import pyarrow as pa
import pyarrow.compute as pc
from pyiceberg.catalog import Catalog, load_catalog
from pyiceberg.expressions import EqualTo
from pyiceberg.table import Table
from pyiceberg.transforms import MonthTransform

from lakehouse.extract import count_source_rows, extract_day, source_table

NAMESPACE = "ga"
SESSIONS = "ga.sessions"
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


def get_catalog() -> Catalog:
    """Connect to Lakekeeper."""
    return load_catalog(
        "lakekeeper",
        type="rest",
        uri="http://lakekeeper:8181/catalog",
        warehouse="bronze",
        **{"header.X-Iceberg-Access-Delegation": "vended-credentials"},  # ask for temporary STS keys
    )


def to_bronze(data: pa.Table, day: dt.date, batch_id: str) -> pa.Table:
    """Turn the text date into a real DATE and add our three tracking columns. Nothing else changes."""
    dates = pc.strptime(data["date"], format="%Y%m%d", unit="s").cast(pa.date32())
    data = data.set_column(data.schema.get_field_index("date"), "date", dates)
    extra = {
        "_ingested_at": pa.scalar(dt.datetime.now(dt.UTC), pa.timestamp("us", tz="UTC")),
        "_source_table": pa.scalar(source_table(day)),
        "_batch_id": pa.scalar(batch_id),
    }
    for name, value in extra.items():
        data = data.append_column(name, pa.repeat(value, data.num_rows))
    # BigQuery marks lists as "never null". Iceberg can't add such a column to a table that has rows.
    return data.cast(pa.schema([field.with_nullable(True) for field in data.schema]))


def ensure_sessions_table(catalog: Catalog, schema: pa.Schema) -> Table:
    """Return the sessions table, created if missing and with any new columns added."""
    if not catalog.table_exists(SESSIONS):
        table = catalog.create_table(SESSIONS, schema=schema)
        with table.update_spec() as spec:
            spec.add_field("date", MonthTransform(), "date_month")  # one partition per month
    table = catalog.load_table(SESSIONS)
    with table.update_schema() as update:
        update.union_by_name(schema)  # adds new columns; rows loaded earlier show NULL for them
    return catalog.load_table(SESSIONS)


def replace_day(table: Table, data: pa.Table, day: dt.date) -> None:
    """Delete this day's rows and write the new ones in a single commit."""
    table.overwrite(data, overwrite_filter=EqualTo("date", day))


def count_day(table: Table, day: dt.date) -> int:
    return table.scan(row_filter=EqualTo("date", day), selected_fields=("date",)).to_arrow().num_rows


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


def load_day(day: dt.date) -> int:
    """Load one day into bronze, check it against BigQuery and return the number of rows stored."""
    batch_id = uuid.uuid4().hex
    data = to_bronze(extract_day(day), day, batch_id)

    catalog = get_catalog()
    catalog.create_namespace_if_not_exists(NAMESPACE)
    table = ensure_sessions_table(catalog, data.schema)

    # Design decision: a day with no rows is not an error, and it never deletes rows already stored.
    if data.num_rows > 0:
        replace_day(table, data, day)

    source_rows = count_source_rows(day)
    loaded_rows = count_day(table, day)
    record_audit(catalog, batch_id, day, source_rows, loaded_rows)
    if source_rows != loaded_rows:
        raise RuntimeError(f"{day}: BigQuery has {source_rows} rows but bronze has {loaded_rows}")
    return loaded_rows
