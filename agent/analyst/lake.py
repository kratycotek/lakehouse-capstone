"""Gold, in any version that still exists (decisions 25 and 29).

DuckLake keeps every version for 14 days: a list of versions in PostgreSQL, and their files in the storage. Both logins used
here can only read gold. Each query names the version it reads, so its text alone says where a number comes from.
"""

import asyncio
import datetime as dt
import logging
import os
import threading
from contextlib import closing
from typing import NamedTuple
from zoneinfo import ZoneInfo

import duckdb
from pydantic import BaseModel, TypeAdapter

from analyst.rows import QueryError, Row, to_cell
from analyst.semantic.model import GOLD, SemanticModel
from analyst.semantic.request import BadRequest, Period

logger = logging.getLogger(__name__)
LAKE_SCHEMA = "ga"
METADATA = f"__ducklake_metadata_{GOLD}"
EXTENSIONS = ("ducklake", "postgres", "httpfs")
MISTAKES = (
    duckdb.BinderException,
    duckdb.CatalogException,
    duckdb.ParserException,
    duckdb.ConversionException,
)
"""Errors that a different query can avoid. Their text names tables and columns, never a login."""


NUMBERS = TypeAdapter(list[tuple[int]])
SNAPSHOTS = TypeAdapter(list[tuple[int, dt.datetime]])
ROWS = TypeAdapter(list[tuple[object, ...]])


class LakeSettings(BaseModel):
    host: str = "localhost"
    port: int = 5432
    database: str = "ducklake_gold"
    user: str = "lake_reader"
    password: str = ""
    storage_endpoint: str = "localhost:9000"
    storage_user: str = "lake-reader"
    storage_password: str = ""
    files: str = "s3://gold/"

    @property
    def available(self) -> bool:
        return bool(self.password and self.storage_password)


class Version(NamedTuple):
    number: int
    written_at: dt.datetime
    released_as: int | None = None
    """The version that `publish` found equal to BigQuery. It can be a few numbers later, with the same data in our tables.
    None if there is no record of a check."""

    def label(self, zone: ZoneInfo) -> str:
        released = f" (released as {self.released_as})" if self.released_as not in (None, self.number) else ""
        return f"gold version {self.number}{released}, written {self.written(zone)}, {self.check}"

    def written(self, zone: ZoneInfo) -> str:
        return f"{self.written_at.astimezone(zone):%Y-%m-%d %H:%M %Z}"

    @property
    def check(self) -> str:
        return "equal to BigQuery" if self.released_as else "no check against BigQuery on record"


class History(NamedTuple):
    sql: str
    """The exact text that found the versions."""
    versions: list[Version]
    """Newest first."""


class Held(NamedTuple):
    """The days that a version has. Silver holds back a day that fails its tests, so there can be a gap."""

    period: Period
    days: frozenset[dt.date]

    def missing(self, period: Period) -> list[dt.date]:
        return [
            day for n in range(period.days) if (day := period.start + dt.timedelta(days=n)) not in self.days
        ]


class Lake:
    def __init__(self, settings: LakeSettings, timezone: str, max_rows: int, timeout_s: int):
        self.zone: ZoneInfo = ZoneInfo(timezone)
        self.max_rows: int = max_rows
        self._settings: LakeSettings = settings
        self.timeout_s: int = timeout_s
        self._gold: duckdb.DuckDBPyConnection | None = None
        self._opening: threading.Lock = threading.Lock()
        self._held: dict[int, Held] = {}

    async def query(self, sql: str) -> list[Row]:
        """Run exactly this text. At most max_rows + 1 rows come back, so a cut result shows."""
        return await asyncio.to_thread(self._query, sql)

    async def history(self, model: SemanticModel, released: int) -> History:
        """The versions in which a table of the Ossie file changed."""
        return await asyncio.to_thread(self._history, model, released)

    async def version_at(self, moment: dt.datetime, model: SemanticModel, released: int) -> Version:
        """What gold looked like at this moment: the last version before it."""
        moment = moment if moment.tzinfo else moment.replace(tzinfo=self.zone)
        versions = (await self.history(model, released)).versions
        for version in versions:
            if version.written_at <= moment:
                return version
        oldest = f"The oldest one kept is {versions[-1].label(self.zone)}." if versions else "None is kept."
        raise BadRequest(f"There is no version of the data from before {moment:%Y-%m-%d %H:%M}. {oldest}")

    async def held(self, version: int, model: SemanticModel) -> Held:
        """The days this version has. A version never changes, so each one is read once."""
        if version not in self._held:
            link = model.calendar_link
            day = f'"{link.from_columns[0]}"'
            table = model.datasets[link.source].at(version)
            [row] = await self.query(f"SELECT string_agg(DISTINCT {day}::VARCHAR, ' ') AS days FROM {table}")
            days = frozenset(dt.date.fromisoformat(found) for found in str(row["days"] or "").split())
            if not days:
                raise BadRequest(f"Gold version {version} is still empty")
            self._held[version] = Held(Period(start=min(days), end=max(days)), days)
        return self._held[version]

    def _query(self, sql: str) -> list[Row]:
        cursor = self._cursor()
        stop = threading.Timer(self.timeout_s, cursor.interrupt)
        stop.start()
        try:
            found = cursor.execute(sql)
            names = [column[0] for column in found.description or []]
            rows = ROWS.validate_python(found.fetchmany(self.max_rows + 1))
        except duckdb.InterruptException as error:
            raise QueryError(f"the query ran longer than {self.timeout_s} seconds") from error
        except MISTAKES as error:
            raise BadRequest(f"Gold can't answer this: {str(error).splitlines()[0]}") from error
        except duckdb.InvalidInputException as error:
            if "No snapshot found" not in str(error):
                raise _unreachable(error) from None
            raise QueryError("this version of gold is no longer kept") from error
        except duckdb.Error as error:
            self._forget()  # the next query opens gold again, for example after PostgreSQL restarted
            raise _unreachable(error) from None
        finally:
            stop.cancel()
            cursor.close()
        return [{name: to_cell(value) for name, value in zip(names, row, strict=True)} for row in rows]

    def _history(self, model: SemanticModel, released: int) -> History:
        tables = [dataset.table for dataset in model.datasets.values()]
        with closing(self._cursor()) as con:
            try:
                sql = _changes(con, tables)
                changed = SNAPSHOTS.validate_python(con.execute(sql).fetchall())
                published = [*_published(con), released]
            except duckdb.Error as error:
                self._forget()
                raise _unreachable(error) from None
        # `publish` can check gold a few versions after it changed, for example because it wrote its own log in between.
        released_as = {
            max((number for number, _ in changed if number <= release), default=None): release
            for release in sorted(published)
        }
        versions = [Version(number, at, released_as.get(number)) for number, at in reversed(changed)]
        return History(sql, versions)

    def _cursor(self) -> duckdb.DuckDBPyConnection:
        """Its own transaction on the one open connection, so parallel questions don't wait for each other."""
        with self._opening:
            if self._gold is None:
                self._gold = _open(self._settings)
            return self._gold.cursor()

    def _forget(self) -> None:
        with self._opening:
            self._gold = None


def _open(settings: LakeSettings) -> duckdb.DuckDBPyConnection:
    """A DuckDB in memory that sees gold, read-only, and can reach nothing but its files."""
    if not settings.available:
        raise QueryError("the agent has no login for gold yet: see LAKE_READER in .env.example")
    folder = os.environ.get("DUCKDB_EXTENSION_DIRECTORY")  # set in the container
    con = duckdb.connect(config={"extension_directory": folder} if folder else {})
    try:
        for extension in EXTENSIONS:
            if not folder:  # the container brings its own, and may not download anything
                con.install_extension(extension)
            con.load_extension(extension)
        _ = con.execute(f"""
            SET memory_limit = '1GB';
            CREATE SECRET lake_login (
                TYPE postgres, HOST {_text(settings.host)}, PORT {settings.port},
                USER {_text(settings.user)}, PASSWORD {_text(settings.password)});
            CREATE SECRET lake_files (
                TYPE s3, KEY_ID {_text(settings.storage_user)}, SECRET {_text(settings.storage_password)},
                ENDPOINT {_text(settings.storage_endpoint)}, REGION 'local-01', URL_STYLE 'path', USE_SSL false);
            ATTACH 'ducklake:postgres:dbname={settings.database}' AS {GOLD} (META_SECRET lake_login, READ_ONLY);
            SET allowed_directories = [{_text(settings.files)}];
            SET enable_external_access = false;
            SET lock_configuration = true""")
    except duckdb.Error as error:
        con.close()
        raise _unreachable(error) from None
    return con


def _unreachable(error: duckdb.Error) -> QueryError:
    """Only the kind of error is logged, because its text can hold the login."""
    logger.warning("Gold can't be read: %s", type(error).__name__)
    return QueryError("gold can't be reached right now")


def _changes(con: duckdb.DuckDBPyConnection, tables: list[str]) -> str:
    """The SQL that finds when these tables changed, oldest first. Merging small files doesn't change what they say."""
    # DuckLake names a new table, but gives only the number of one that got or lost rows.
    numbers = f"""
        SELECT table_id FROM {METADATA}.ducklake_table JOIN {METADATA}.ducklake_schema USING (schema_id)
        WHERE schema_name = ? AND list_contains(?, table_name) ORDER BY 1"""
    found = NUMBERS.validate_python(con.execute(numbers, [LAKE_SCHEMA, tables]).fetchall())
    names = [f"{LAKE_SCHEMA}.{table}" for table in tables] + [str(number) for (number,) in found]
    return f"""SELECT snapshot_id, snapshot_time
FROM ducklake_snapshots('{GOLD}')
WHERE len(map_keys(changes)) > 0 AND NOT list_contains(map_keys(changes), 'merge_adjacent')
    AND list_has_any(flatten(map_values(changes)), [{", ".join(map(_text, names))}])
ORDER BY 1"""


def _published(con: duckdb.DuckDBPyConnection) -> list[int]:
    """The versions that `publish` found equal to BigQuery. The log is newer than some lakehouses."""
    exists = f"SELECT 1 FROM duckdb_tables() WHERE database_name = '{GOLD}' AND table_name = 'release_log'"
    if not con.execute(exists).fetchone():
        return []
    rows = con.execute(f"SELECT gold_version FROM {GOLD}.{LAKE_SCHEMA}.release_log").fetchall()
    return [number for (number,) in NUMBERS.validate_python(rows)]


def lake_settings(
    database_host: str, database_password: str, storage_password: str, storage: str
) -> LakeSettings:
    return LakeSettings(
        host=database_host,
        password=database_password,
        storage_password=storage_password,
        storage_endpoint=storage,
    )


def _text(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"
