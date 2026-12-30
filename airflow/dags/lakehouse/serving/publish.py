"""Copy gold to PostgreSQL for Power BI: only the tables and columns that the Ossie file names."""

import logging

from lakehouse.lake import attach_gold_at, attach_serving, connect
from lakehouse.semantic import MODEL, dataset_sql, find_problems, load_model

log = logging.getLogger(__name__)


def check_ossie(version: int) -> None:
    """Fail if the Ossie file is invalid, or names something that isn't in this version of gold."""
    con = connect()
    attach_gold_at(con, version)
    if problems := find_problems(con, load_model(), "checked_gold"):
        raise RuntimeError("The Ossie file doesn't fit gold: " + "; ".join(problems))


def copy(version: int) -> None:
    """Replace everything in the schema "serving" at once.

    The new tables are filled next to the old ones. If anything goes wrong, Power BI keeps the old ones.
    """
    con = connect()
    attach_gold_at(con, version)
    attach_serving(con)

    def postgres(sql: str) -> None:  # several statements in one call are one transaction
        con.execute("CALL postgres_execute('serving', ?)", [sql])

    postgres("DROP SCHEMA IF EXISTS serving_next CASCADE; CREATE SCHEMA serving_next")
    con.execute("CALL pg_clear_cache()")  # otherwise DuckDB doesn't see the new schema
    model = load_model()
    for dataset in model["datasets"]:
        name = dataset["name"]
        query = dataset_sql(dataset, "checked_gold")
        con.execute(f"CREATE TABLE serving.serving_next.{name} AS {query}")
        postgres(f"ALTER TABLE serving_next.{name} ADD PRIMARY KEY ({', '.join(dataset['primary_key'])})")
        expected = con.execute(f"SELECT count(*) FROM ({query})").fetchone()[0]
        copied = con.execute(f"SELECT count(*) FROM serving.serving_next.{name}").fetchone()[0]
        if copied != expected:
            raise RuntimeError(f"{name}: copied {copied} of {expected} rows")
        log.info("%s: %s rows", name, copied)
    for link in model[
        "relationships"
    ]:  # PostgreSQL refuses a visit whose channel, device or day doesn't exist
        postgres(
            f"ALTER TABLE serving_next.{link['from']} ADD CONSTRAINT {link['name']} "
            f"FOREIGN KEY ({', '.join(link['from_columns'])}) "
            f"REFERENCES serving_next.{link['to']} ({', '.join(link['to_columns'])})"
        )
    # The agent reads its definitions from here, so it never uses a formula that wasn't checked with this data.
    # The report shows when this data was last compared with BigQuery. Only one publish runs at a time, so that is ours.
    con.execute(
        """
        CREATE TABLE serving.serving_next.release AS
        SELECT ?::BIGINT AS gold_version, now()::TIMESTAMPTZ AS published_at, ? AS ossie_file,
            max(checked_at) AS checked_at, count(DISTINCT day) AS days_checked
        FROM gold.ga.reconciliation""",
        [version, MODEL.read_text()],
    )
    postgres("DROP SCHEMA IF EXISTS serving CASCADE; ALTER SCHEMA serving_next RENAME TO serving")
    log.info("Power BI now reads gold version %s", version)
