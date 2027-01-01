"""The rows a query returns, wherever it ran."""

import datetime as dt
from decimal import Decimal

type Cell = str | int | float | bool | None
type Row = dict[str, Cell]


class QueryError(Exception):
    """A database refused or couldn't finish a query."""


def to_cell(value: object) -> Cell:
    """Numbers get at most 2 decimals, the way answers show them."""
    if isinstance(value, Decimal) and value.as_tuple().exponent == 0:
        return int(value)  # DuckDB and PostgreSQL add up whole numbers as decimals
    if isinstance(value, Decimal | float):
        return round(float(value), 2)
    if isinstance(value, dt.date | dt.datetime):
        return value.isoformat()
    if value is None or isinstance(value, str | int):
        return value
    return str(value)
