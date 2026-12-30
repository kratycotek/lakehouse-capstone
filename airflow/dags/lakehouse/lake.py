"""DuckDB connection to bronze (read-only), silver and gold. dbt has its own in dbt/profiles.yml."""

import os

import duckdb


def connect() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    for extension in ("httpfs", "avro", "iceberg", "ducklake", "postgres"):
        con.load_extension(extension)
    con.execute("SET memory_limit = '1GB'")
    con.execute(f"""
        CREATE SECRET ducklake_login (
            TYPE postgres, HOST 'postgres', USER 'ducklake', PASSWORD '{os.environ["DUCKLAKE_DB_PASSWORD"]}'
        )""")
    for layer in ("silver", "gold"):
        con.execute(f"""
            CREATE SECRET {layer}_bucket (
                TYPE s3, SCOPE 's3://{layer}', KEY_ID 'pipeline', SECRET '{os.environ["SILO_PIPELINE_PASSWORD"]}',
                ENDPOINT 'silo:9000', REGION 'local-01', URL_STYLE 'path', USE_SSL false
            )""")
    con.execute("""
        ATTACH 'bronze' AS bronze (
            TYPE iceberg, ENDPOINT 'http://lakekeeper:8181/catalog', AUTHORIZATION_TYPE 'none', READ_ONLY
        )""")
    for layer in ("silver", "gold"):
        con.execute(f"""
            ATTACH 'ducklake:postgres:dbname=ducklake_{layer}' AS {layer} (
                META_SECRET ducklake_login, DATA_PATH 's3://{layer}/'
            )""")
    return con


def attach_gold_at(con: duckdb.DuckDBPyConnection, version: int) -> None:
    """Add gold as it was at this version, read-only, under the name checked_gold."""
    con.execute(f"""
        ATTACH 'ducklake:postgres:dbname=ducklake_gold' AS checked_gold (
            META_SECRET ducklake_login, SNAPSHOT_VERSION {int(version)}
        )""")


def attach_serving(con: duckdb.DuckDBPyConnection) -> None:
    """Add the PostgreSQL database that Power BI reads."""
    con.execute("ATTACH 'dbname=serving' AS serving (TYPE postgres, SECRET ducklake_login)")


def has_other_types(con: duckdb.DuckDBPyConnection, candidate: str, target: str) -> bool:
    """Return whether a column changed its type. Inserting would silently turn the new values into the old type."""
    old, new = (
        {row[0]: row[1] for row in con.execute(f"DESCRIBE {t}").fetchall()} for t in (target, candidate)
    )
    return any(new[name] != kind for name, kind in old.items() if name in new)


def add_new_columns(con: duckdb.DuckDBPyConnection, candidate: str, target: str) -> None:
    """Add columns that only the candidate has. Days that aren't rebuilt show NULL there."""
    existing = {row[0] for row in con.execute(f"DESCRIBE {target}").fetchall()}
    for name, kind, *_ in con.execute(f"DESCRIBE {candidate}").fetchall():
        if name not in existing:
            con.execute(f'ALTER TABLE {target} ADD COLUMN "{name}" {kind}')
