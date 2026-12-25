"""DuckDB connection to bronze (read-only) and silver. dbt has its own in dbt/profiles.yml."""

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
    con.execute(f"""
        CREATE SECRET silver_bucket (
            TYPE s3, SCOPE 's3://silver', KEY_ID 'pipeline', SECRET '{os.environ["SILO_PIPELINE_PASSWORD"]}',
            ENDPOINT 'silo:9000', REGION 'local-01', URL_STYLE 'path', USE_SSL false
        )""")
    con.execute("""
        ATTACH 'bronze' AS bronze (
            TYPE iceberg, ENDPOINT 'http://lakekeeper:8181/catalog', AUTHORIZATION_TYPE 'none', READ_ONLY
        )""")
    con.execute("""
        ATTACH 'ducklake:postgres:dbname=ducklake_silver' AS silver (
            META_SECRET ducklake_login, DATA_PATH 's3://silver/'
        )""")
    return con
