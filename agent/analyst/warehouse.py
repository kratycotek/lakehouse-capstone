"""The `serving` database, the same one Power BI reads, through a login that can only read."""

import asyncio
import datetime as dt
from collections.abc import Sequence
from decimal import Decimal
from typing import LiteralString, cast

import psycopg
from psycopg.rows import DictRow, dict_row

from analyst.rows import Cell, Row
from analyst.semantic.compiler import SCHEMA

WRITE_ACCESS = """
    SELECT rolsuper
        OR has_schema_privilege(%(schema)s, 'CREATE')
        OR EXISTS (
            SELECT FROM information_schema.role_table_grants
            WHERE table_schema = %(schema)s AND privilege_type <> 'SELECT'
        ) AS can_write
    FROM pg_roles WHERE rolname = current_user
"""


class QueryError(Exception):
    """The database refused or couldn't finish a query."""


class Warehouse:
    """Opens a connection per query: `publish` replaces the whole schema, and a new one always fits it."""

    def __init__(self, url: str, max_rows: int, timeout_s: int):
        self.max_rows: int = max_rows
        self._url: str = url
        self._timeout_s: int = timeout_s
        self._read_only_checked: bool = False

    async def query(self, sql: str, values: Sequence[object] | None = None) -> list[Row]:
        """Run one query; at most max_rows + 1 rows come back, so a cut result shows."""
        return await asyncio.to_thread(self._run, sql, values)

    def _run(self, sql: str, values: Sequence[object] | None) -> list[Row]:
        settings = {
            "default_transaction_read_only": "on",
            "statement_timeout": self._timeout_s * 1000,
            "search_path": SCHEMA,
        }
        options = " ".join(f"-c {name}={value}" for name, value in settings.items())
        try:
            with psycopg.Connection[DictRow].connect(
                self._url, options=options, connect_timeout=5, row_factory=dict_row
            ) as con:
                if not self._read_only_checked:
                    self._check_read_only(con)
                # The text comes from our compiler, or has passed the SQL guard; the login can only read.
                # A named cursor leaves the result in PostgreSQL, so a huge one never fills our memory.
                cursor = con.cursor("answer")
                rows = cursor.execute(cast("LiteralString", sql), values).fetchmany(self.max_rows + 1)
        except psycopg.errors.QueryCanceled as error:
            raise QueryError(f"the query ran longer than {self._timeout_s} seconds") from error
        except psycopg.OperationalError as error:
            raise QueryError("the database can't be reached") from error
        except psycopg.Error as error:
            raise QueryError(str(error).splitlines()[0]) from error
        return [_to_row(row) for row in rows]

    def _check_read_only(self, con: psycopg.Connection[DictRow]) -> None:
        row = con.execute(WRITE_ACCESS, {"schema": SCHEMA}).fetchone()
        if row is None or row["can_write"]:
            raise QueryError("this login can do more than read, so the agent doesn't use it")
        self._read_only_checked = True


def _to_row(values: dict[str, object]) -> Row:
    return {name: to_cell(value) for name, value in values.items()}


def to_cell(value: object) -> Cell:
    """Numbers get at most 2 decimals, the way answers show them."""
    if isinstance(value, Decimal) and value.as_tuple().exponent == 0:
        return int(value)  # PostgreSQL adds up whole numbers as decimals
    if isinstance(value, Decimal | float):
        return round(float(value), 2)
    if isinstance(value, dt.date | dt.datetime):
        return value.isoformat()
    if value is None or isinstance(value, str | int):
        return value
    return str(value)
